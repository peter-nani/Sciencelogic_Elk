##################################################################################################
## Author      :: PRASANNA KUMAR VUNDATY
## Description :: Modular Linux Monitoring (CPU + Logs) with Snippet API & Heavy Debugging
## Version     :: 9.1
##################################################################################################

import re
import time
import paramiko
from collections import defaultdict

# --- ScienceLogic API / Legacy Fallback ---
try:
    from sl.snippet_api.automation import generate_alert
    from sl.snippet_api.platform_definitions import SiloXType
    USE_MODERN_API = True
    print("DEBUG: Using modern sl.snippet_api")
except ImportError:
    from silo_common import snippets as em7_snippets
    USE_MODERN_API = False
    print("DEBUG: Using legacy silo_common snippets")

# --- Configuration ---
CONFIG = {
    "REMOTE_OFFSET_DIR": "/tmp/log_offsets",
    "MAX_RUNTIME": 300,
    "SAFE_MARGIN": 10,
    "CHECKPOINT_INTERVAL": 60,
    "PREFIX_STRING": "UNIX_APP",
    "SEVERITY": "1",
    "LINUX_FILES": ['/var/log/auto_hr.log'],
    "USE_REMOTE_STREAMING": True 
}

LEGACY_PATTERNS = [
    'object has no attribute', 'connection reset by peer',
    'Method instance argument', 'index out of range',
    'No_case_status', 'WstxUnexpectedCharException',
    'Server raised fault', 'Vesta Trap Communication Check Error',
    'Your account is not authorized', 'User has insufficient capabilities',
    "above exception, another exception occurred",
    'The above exception was the direct cause of the following exception'
]

# ==========================================
# 1. OPTIMIZED PATTERN MATCHER
# ==========================================
class PatternMatcher:
    def __init__(self, patterns):
        print("DEBUG: Initializing PatternMatcher with {0} patterns".format(len(patterns)))
        self.grep_regex = "|".join(patterns)
        self.local_regex = re.compile("|".join(re.escape(p) for p in patterns), re.I)

# ==========================================
# 2. SSH CONNECTION UTILITY
# ==========================================
def get_ssh_connection(host, port, username, password):
    print("DEBUG: Attempting SSH connection to {0}:{1} with user {2}".format(host, port, username))
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    ssh.connect(host, port, username, password, timeout=20, allow_agent=False, look_for_keys=False)
    print("DEBUG: SSH Connection Successful")
    return ssh

# ==========================================
# 3. LOG MONITOR MODULE
# ==========================================
class LogMonitor:
    def __init__(self, ssh_session, log_path, device_id, matcher):
        print("DEBUG: Initializing LogMonitor for file: {0} for DID: {1}".format(log_path, device_id))
        self.ssh = ssh_session
        self.path = log_path
        self.did = device_id
        self.matcher = matcher
        self.offset_file = "{0}/{1}.offset".format(CONFIG['REMOTE_OFFSET_DIR'], log_path.replace('/', '_'))

    def _get_state(self):
        print("DEBUG: Checking state for {0}".format(self.path))
        self.ssh.exec_command("mkdir -p {0}".format(CONFIG['REMOTE_OFFSET_DIR']))
        
        _, stdout, _ = self.ssh.exec_command("[ -f {0} ] && cat {0} || echo 0".format(self.offset_file))
        last = stdout.read().decode().strip()
        
        _, stdout, _ = self.ssh.exec_command("wc -l < {0}".format(self.path))
        total = stdout.read().decode().strip()
        
        l_val = int(last) if last.isdigit() else 0
        t_val = int(total) if total.isdigit() else 0
        
        print("DEBUG: Remote Offset: {0} | Total Lines: {1}".format(l_val, t_val))
        
        if l_val > t_val:
            print("DEBUG: Log rotation detected. Resetting offset to 0.")
            return 0, t_val
        return l_val, t_val

    def _trigger_alert(self, line):
        print("DEBUG: Pattern MATCH found! Generating Alert...")
        message = "{0}-LogMonAlert: {1} ; File: {2}".format(CONFIG['PREFIX_STRING'], line.strip(), self.path)
        if USE_MODERN_API:
            generate_alert(message=message, xid=int(self.did), xtype=SiloXType.SILO_DEVICE.value)
        else:
            em7_snippets.generate_alert(message, self.did, CONFIG['SEVERITY'])

    def scan(self, start_ts):
        current_off, total_lines = self._get_state()
        print("DEBUG: Starting scan from line {0}".format(current_off))
        
        if CONFIG["USE_REMOTE_STREAMING"]:
            print("DEBUG: Using Method 1: Remote Grep Streaming")
            cmd = "sed -n '{0},$p' {1} | grep -Ei '{2}'".format(current_off + 1, self.path, self.matcher.grep_regex)
            _, stdout, _ = self.ssh.exec_command(cmd)
            for line in stdout:
                self._trigger_alert(line)
            
            print("DEBUG: Updating remote offset to {0}".format(total_lines))
            self.ssh.exec_command("echo {0} > {1}".format(total_lines, self.offset_file))
        else:
            print("DEBUG: Using Method 2: Local Line-by-Line")
            _, stdout, _ = self.ssh.exec_command("sed -n '{0},$p' {1}".format(current_off + 1, self.path))
            processed = current_off
            for line in stdout:
                if (time.time() - start_ts) >= (CONFIG['MAX_RUNTIME'] - CONFIG['SAFE_MARGIN']):
                    break
                processed += 1
                if self.matcher.local_regex.search(line):
                    self._trigger_alert(line)
            self.ssh.exec_command("echo {0} > {1}".format(processed, self.offset_file))

# ==========================================
# 4. MAIN EXECUTION LOGIC
# ==========================================
def main(host, port, user, pwd, did):
    start_ts = time.time()
    results = {'log': [], 'duration': []}
    matcher = PatternMatcher(LEGACY_PATTERNS)
    ssh = None

    print("DEBUG: --- START SNIPPET EXECUTION ---")
    
    try:
        if not host or "POPULATE" in str(host).upper():
            # Fallback to self.ip if cred_host is the placeholder
            host = getattr(self, 'ip', host)

        print("DEBUG: Final Host: {0} | User: {1} | DID: {2}".format(host, user, did))
        
        ssh = get_ssh_connection(host, port, user, pwd)
        
        # 1. CPU Metrics
        print("DEBUG: Collecting CPU metrics")
        _, stdout, _ = ssh.exec_command("ps -eo pid,ppid,%cpu,%mem,args --sort=-%cpu | head -6")
        lines = stdout.readlines()
        print("DEBUG: ps command returned {0} lines".format(len(lines)))

        # 2. Log Monitoring
        for log_path in CONFIG['LINUX_FILES']:
            monitor = LogMonitor(ssh, log_path, did, matcher)
            monitor.scan(start_ts)

        print("DEBUG: All log files processed successfully")
        results['log'].append((0, "Success on host: {0}".format(host)))

    except Exception as e:
        error_context = "Host: {0} | Error: {1}".format(host, str(e))
        print("DEBUG ERROR: {0}".format(error_context))
        results['log'] = [(0, error_context)]
    
    finally:
        if ssh:
            print("DEBUG: Closing SSH connection")
            ssh.close()
        
        exec_duration = time.time() - start_ts
        print("DEBUG: Snippet Execution Time: {0:.4f}s".format(exec_duration))
        results['duration'].append((0, exec_duration))
        
        result_handler.update(results)
        print("DEBUG: --- END SNIPPET EXECUTION ---")

# ==========================================
# 5. ENTRY POINT
# ==========================================
# Retrieve credentials and DID from ScienceLogic framework
cred_host = self.cred_details.get('cred_host')
cred_user = self.cred_details.get('cred_user')
cred_pwd  = self.cred_details['cred_pwd']
print(f"DEBUG: --- {cred_pwd} ---")
current_did = self.did

# Handle potential 'POPULATE' in username (common in SL1 Snippet Test)
if "POPULATE" in str(cred_user).upper():
    cred_user = "root"  # Optional hardcoded fallback for testing

# Run the logic
main(cred_host, 22, cred_user, cred_pwd, current_did)


# LEGACY_PATTERNS = [
#     'object has no attribute',
#     'connection reset by peer',
#     'Method instance argument',
#     'index out of range',
#     'No_case_status',
#     'WstxUnexpectedCharException',
#     'Server raised fault',
#     'Vesta Trap Communication Check Error',
#     'Your account is not authorized',
#     'User has insufficient capabilities'
# ]