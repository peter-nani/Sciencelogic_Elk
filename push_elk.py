##################################################################################################
## Author      ::  PRASANNA KUMAR VUNDATY
## Description ::  Pulling Top CPU processes and Shipping Logs to ELK (HTTPS)
## Modified on ::  02/10/2026
##################################################################################################

import paramiko
import time
import requests
from requests.auth import HTTPBasicAuth
from collections import defaultdict
import urllib3

# Suppress insecure request warnings for self-signed ELK certs
# urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
ELK_URL = "https://<ELK IP>/<ELK_INDEX>/_doc"
ELK_USER = "USERNAME"
ELK_PASS = "PASSWORD"

REMOTE_OFFSET_DIR = "/tmp/log_offsets"
MAX_RUNTIME = 300
SAFE_MARGIN = 10
CHECKPOINT_INTERVAL = 60

linux_files = [
    '/var/log/auto_hr.log'
]


def get_ssh_connection(host, port, username, password):
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    ssh.connect(host, port, username, password)
    return ssh

def get_total_lines(ssh, log_path):
    cmd = "wc -l < {0}".format(log_path)
    _, stdout, _ = ssh.exec_command(cmd)
    output = stdout.read().decode().strip()
    return int(output) if output.isdigit() else 0

def get_cpu_metrics(ssh):
    num_proc_to_display = 6
    command = "ps -eo pid,ppid,%cpu,%mem,args --sort=-%cpu | head -{0}".format(num_proc_to_display)
    stdin, stdout, stderr = ssh.exec_command(command)
    result = stdout.readlines()

    results = defaultdict(list)

    for data in range(1, len(result)):
        split_line = result[data].split()
        if len(split_line) >= 5:
            results['pid'].append((data-1, int(split_line[0])))
            results['cpu'].append((data-1, split_line[2]))
            results['process'].append((data-1, split_line[4]))

    return results

def ensure_offset_dir(ssh, directory):
    ssh.exec_command("mkdir -p {0}".format(directory))

def read_offset(ssh, offset_file):
    _, stdout_off, _ = ssh.exec_command(
        "[ -f {0} ] && cat {0} || echo 0".format(offset_file)
    )
    return int(stdout_off.read().decode().strip() or 0)

def write_offset(ssh, offset_file, line_number):
    ssh.exec_command(
        "echo {0} > {1}".format(line_number, offset_file)
    )

def should_exit(start_time, max_runtime, safe_margin):
    elapsed = time.time() - start_time
    return elapsed >= (max_runtime - safe_margin)

def should_checkpoint(last_checkpoint_time, interval):
    return (time.time() - last_checkpoint_time) >= interval

def push_to_elk(log_line, file_source, host):
    payload = {
        "@timestamp": time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        "message": log_line,
        "source_file": file_source,
        "host": host
    }

    try:
        response = requests.post(
            ELK_URL,
            json=payload,
            auth=HTTPBasicAuth(ELK_USER, ELK_PASS),
            verify=False,
            timeout=5
        )

        print("ELK Response:", response.status_code)

        return response.status_code

    except Exception as e:
        print("ELK Push Failed: {0}".format(str(e)))
        return None


def process_log_file(
    ssh,
    log_path,
    offset_dir,
    start_time,
    max_runtime,
    safe_margin,
    checkpoint_interval,
    host
):
    safe_name = log_path.replace('/', '_')
    offset_file = "{0}/{1}.offset".format(offset_dir, safe_name)

    last_line = read_offset(ssh, offset_file)
    total_lines = get_total_lines(ssh, log_path)
    if total_lines < last_line:
        print("Rotation detected. Resetting offset.")
        write_offset(ssh, offset_file, 0)

        push_to_elk(
            "Log file rotated. Offset reset to 0.",
            log_path,
            host
        )

        last_line = 0

    # Build streaming command HERE
    ship_cmd = "sed -n '{0},$p' {1}".format(last_line + 1, log_path)

    _, stdout_log, _ = ssh.exec_command(ship_cmd)

    current_line_number = last_line
    last_checkpoint_time = time.time()

    for line in stdout_log:

        if should_exit(start_time, max_runtime, safe_margin):
            print("Graceful exit: Saving offset before timeout...")
            write_offset(ssh, offset_file, current_line_number)
            return

        clean_line = line.strip()
        if not clean_line:
            continue

        status = push_to_elk(clean_line, log_path, host)

        if status and status in [200, 201]:
            current_line_number += 1

        if should_checkpoint(last_checkpoint_time, checkpoint_interval):
            print("Checkpoint: Writing offset at line", current_line_number)
            write_offset(ssh, offset_file, current_line_number)
            last_checkpoint_time = time.time()

    # Final write
    print("Final offset write at line", current_line_number)
    write_offset(ssh, offset_file, current_line_number)

def main():
    start_time = time.time()

    host = self.cred_details['cred_host']
    port = 22
    username = self.cred_details['cred_user']
    password = self.cred_details['cred_pwd']

    ssh = get_ssh_connection(host, port, username, password)

    try:
        RESULTS = get_cpu_metrics(ssh)

        ensure_offset_dir(ssh, REMOTE_OFFSET_DIR)

        for log_path in linux_files:
            process_log_file(
                ssh,
                log_path,
                REMOTE_OFFSET_DIR,
                start_time,
                MAX_RUNTIME,
                SAFE_MARGIN,
                CHECKPOINT_INTERVAL,
                host
            )

        RESULTS['log'].append((0, "Success: Metrics and Logs pushed to ELK safely"))
        result_handler.update(RESULTS)

    except Exception as e:
        print("ERROR:", e)
        result_handler.update({'log': [(0, "Snippet Error: {0}".format(str(e)))]})

    finally:
        ssh.close()


main()
