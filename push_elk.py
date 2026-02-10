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
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# --- CONFIG FOR ELK SHIPPING ---
ELK_URL = "https://<ELK IP>/<ELK_INDEX>/_doc"
ELK_USER = "USERNAME"
ELK_PASS = "PASSWORD"

REMOTE_OFFSET_DIR = "/tmp/sl1_offsets"
linux_files = [
    '/var/log/auto_hr.log'
]

# --- FUNCTION TO PUSH TO ELK ---
def push_to_elk(log_line, file_source):
    """Mimics the working curl -k -u command using requests"""
    payload = {
        "@timestamp": time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        "message": log_line,
        "source_file": file_source,
        "host": self.cred_details.get('cred_host', 'unknown')
    }
    try:
        response = requests.post(
            ELK_URL,
            json=payload,
            auth=HTTPBasicAuth(ELK_USER, ELK_PASS),
            verify=False, # Equivalent to curl -k
            timeout=5
        )
        print("ELK Response: {0} - {1}".format(response.status_code, response.text))
        return response.status_code
    except Exception as e:
        print("ELK Push Failed: {0}".format(str(e)))
        return None

# --- MAIN LOGIC ---
try:
    host = self.cred_details['cred_host']
    port = 22
    username = self.cred_details['cred_user']
    password = self.cred_details['cred_pwd']

    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    ssh.connect(host, port, username, password)

    # 1. TASK: CPU Metrics (Existing Logic)
    num_proc_to_display = 6
    command = "ps -eo pid,ppid,%cpu,%mem,args --sort=-%cpu | head -{0}".format(num_proc_to_display)
    stdin, stdout, stderr = ssh.exec_command(command)
    result = stdout.readlines()
    
    RESULTS = defaultdict(list)
    for data in range(1, len(result)):
        split_line = result[data].split()
        if len(split_line) >= 5:
            RESULTS['pid'].append((data-1, int(split_line[0])))
            RESULTS['cpu'].append((data-1, split_line[2]))
            RESULTS['process'].append((data-1, split_line[4]))
    
    # 2. TASK: Read New Logs and Push to ELK
    ssh.exec_command("mkdir -p {0}".format(REMOTE_OFFSET_DIR)) #ensures that the folder /tmp/sl1_offsets exists on the remote target server. This folder will store small text files that act as "bookmarks." If the folder isn't there, the script would fail when trying to save the progress.
    
    for log_path in linux_files:
        safe_name = log_path.replace('/', '_') #It converts a path like /var/log/auto_hr.log into _var_log_auto_hr.log.offset, which is a safe filename to use for the offset file. we might be monitoring multiple files. By replacing slashes with underscores, we create a unique, valid filename for every log path.
        offset_file = "{0}/{1}.offset".format(REMOTE_OFFSET_DIR, safe_name) 
        
        # Get last line read
        _, stdout_off, _ = ssh.exec_command("[ -f {0} ] && cat {0} || echo 0".format(offset_file)) #It tells the remote server: "If this offset file exists, tell me the number inside it; otherwise, tell me 0." The variable last_line now knows exactly where we stopped during the last run. If it's the first time running, it starts at 0.
        last_line = int(stdout_off.read().decode().strip() or 0)
        # Get current data (sed is more efficient than reading whole file into memory)
        ship_cmd = "sed -n '{0},$p' {1}".format(last_line + 1, log_path) ##Instead of downloading a massive 1GB log file, we use the sed command on the remote server to stream only the lines starting from last_line + 1 to the end of the file ($p). This is very "light" on the network. Only the new text is sent over the SSH tunnel to our SL1 collector.
        _, stdout_log, _ = ssh.exec_command(ship_cmd)
        new_lines = stdout_log.readlines()
        
        if new_lines:
            print("Shipping {0} lines to ELK...".format(len(new_lines)))
            for line in new_lines: #It iterates through the list of new lines.
                clean_line = line.strip() #It removes any leading or trailing whitespace characters from the log line, ensuring that the data sent to ELK is clean and formatted correctly. This is important because extra spaces or newline characters can cause issues when indexing logs in ELK.
                if clean_line:
                    push_to_elk(clean_line, log_path)
            
            # Update offset only after successful read
            ssh.exec_command("echo $(wc -l < {0}) > {1}".format(log_path, offset_file)) #It counts the current total lines in the log file (wc -l) and overwrites the .offset file with that new number.

    RESULTS['log'].append((0, "Success: Metrics and Logs pushed to ELK"))
    result_handler.update(RESULTS)

except Exception as ee:
    print("ERROR:", ee)
    result_handler.update({'log': [(0, "Snippet Error: {0}".format(str(ee)))]})
finally:
    try:
        ssh.close()
    except:
        pass