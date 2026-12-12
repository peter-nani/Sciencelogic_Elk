# SL1-to-ELK Log Shipper & CPU Monitor (`push_elk.py`)

A Python-based **ScienceLogic SL1 (Skylar One) Dynamic Application Snippet** that monitors target Linux servers agentlessly over SSH—collecting Top 5 CPU-consuming processes and shipping new log lines to Elasticsearch (ELK) over HTTPS with stateful offset tracking, log-rotation recovery, periodic checkpointing, and a built-in runtime timeout guard.

---

## Flowchart

![push_elk.py Execution Flowchart](push_elk_flowchart.png)

---

## Overview

Because ScienceLogic SL1 / target appliances may restrict installing third-party log shippers (such as Filebeat), `push_elk.py` runs inside an SL1 Dynamic Application Snippet and performs two tasks per polling cycle:

1. **Top CPU Process Collection (`get_cpu_metrics`)**  
   Connects via Paramiko SSH (port `22`) and executes:
   ```bash
   ps -eo pid,ppid,%cpu,%mem,args --sort=-%cpu | head -6
   ```
   Returns the top 5 CPU-consuming processes (`pid`, `cpu`, `process`) to SL1 via `result_handler.update(RESULTS)`.

2. **Stateful Log Shipping to ELK (`process_log_file` & `push_to_elk`)**  
   Streams unread lines from each configured file in `linux_files` using `sed`, ships each non-empty line as a JSON document to Elasticsearch via HTTPS (`HTTPBasicAuth`), and persists the read position in `/tmp/log_offsets/` on the remote host.

---

## Prerequisites

- **SL1 Collector Visibility:** Network access from the SL1 Collector to:
  - Target Linux host on **TCP Port 22 (SSH)**
  - Elasticsearch / ELK endpoint configured in `ELK_URL` (typically **TCP Port 9200 (HTTPS)**)
- **SL1 Credential Alignment:** A Basic/SSH Credential aligned with the Dynamic Application providing:
  - `self.cred_details['cred_host']`
  - `self.cred_details['cred_user']`
  - `self.cred_details['cred_pwd']`
- **Target Permissions:** The SSH user must have read permission on all files listed in `linux_files` and write permission to `REMOTE_OFFSET_DIR` (`/tmp/log_offsets`).
- **Python Dependencies (on SL1 Collector):** `paramiko`, `requests`, `urllib3` (standard in SL1 Python environments).

---

## Configuration (`push_elk.py`)

Update the configuration constants at the top of `push_elk.py` before deploying into your SL1 Dynamic Application:

| Constant | Default Value | Description |
| --- | --- | --- |
| `ELK_URL` | `"https://<ELK IP>/<ELK_INDEX>/_doc"` | Elasticsearch document ingestion endpoint. |
| `ELK_USER` | `"USERNAME"` | Username for `HTTPBasicAuth`. |
| `ELK_PASS` | `"PASSWORD"` | Password for `HTTPBasicAuth`. |
| `REMOTE_OFFSET_DIR` | `"/tmp/log_offsets"` | Remote directory storing `.offset` bookmark files. |
| `MAX_RUNTIME` | `300` | Maximum allowed snippet runtime in seconds. |
| `SAFE_MARGIN` | `10` | Safety buffer (seconds) subtracted from `MAX_RUNTIME` (`290s` effective limit). |
| `CHECKPOINT_INTERVAL` | `60` | Interval (seconds) for writing mid-run offset checkpoints. |
| `linux_files` | `['/var/log/mysql.log']` | List of remote log file paths to ship. |

> **SSL Note:** `push_to_elk()` sends requests with `verify=False` and `timeout=5` to support internal/self-signed ELK certificates. Uncomment `urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)` at line 15 if you want to suppress SSL warning logs.

---

## How Execution & Offset Tracking Work

1. **Offset File Naming:**  
   For each path in `linux_files`, slashes are replaced with underscores:
   - Example: `/var/log/mysql.log` → `/tmp/log_offsets/_var_log_mysql.log.offset`
   - If the `.offset` file does not exist yet, `read_offset()` returns `0`.

2. **Log Rotation Detection:**  
   Before reading, `get_total_lines()` runs `wc -l < {log_path}`.  
   If `total_lines < last_line`, the script assumes the log rotated/truncated, resets the `.offset` file to `0`, pushes a `"Log file rotated. Offset reset to 0."` message to ELK, and starts from line `1`.

3. **Incremental Extraction (`sed`):**  
   Reads from `last_line + 1` to the current end of file (`$`) using:
   ```bash
   sed -n '<last_line + 1>,$p' <log_path>
   ```

4. **JSON Payload Sent to ELK:**
   ```json
   {
     "@timestamp": "2026-12-08T12:00:00Z",
     "message": "<log line>",
     "source_file": "/var/log/mysql.log",
     "host": "<cred_host>"
   }
   ```
   `current_line_number` increments only when `push_to_elk()` returns HTTP `200` or `201`.

5. **Checkpointing & Graceful Timeout Exit:**
   - Every `60` seconds (`CHECKPOINT_INTERVAL`), the script writes `current_line_number` to the remote `.offset` file so progress is preserved if the run is interrupted.
   - Before each line, `should_exit()` checks if `elapsed >= MAX_RUNTIME - SAFE_MARGIN` (`290` seconds). If reached, it saves `current_line_number` and exits `process_log_file()` early before SL1 kills the snippet.

6. **SL1 Result Output:**  
   Updates `result_handler` with `RESULTS` keys: `pid`, `cpu`, `process`, and `log` (`"Success: Metrics and Logs pushed to ELK safely"` or `"Snippet Error: <exception>"`), then closes the SSH session in `finally`.

---

## SL1 Dynamic App Behavior: Does It Run Continuously Until EOF?

- **Normal / small log delta:** **Yes** — once triggered by SL1, it streams all lines from `last_line + 1` up to the current end of the file (`$`) via `sed`, writes the final offset, updates SL1 `result_handler`, and exits. It does **not** remain open like `tail -f` waiting for future lines; the next scheduled SL1 polling cycle picks up newly appended lines.
- **Large backlog (> 290 seconds to ship):** **No (not in a single trigger)** — because each log line performs a synchronous HTTPS `POST` (`timeout=5`), a large backlog will hit the `MAX_RUNTIME - SAFE_MARGIN` (`290s`) guard. When hit, the script saves its current offset and exits gracefully, then resumes from that saved offset on the next SL1 Dynamic App polling run until it catches up to EOF.
- **Important SL1 Timeout Alignment:** Make sure your SL1 Dynamic Application's configured snippet/polling timeout is **greater than `MAX_RUNTIME` (`300s`)**, or lower `MAX_RUNTIME` (e.g., to `120` or `60`) to stay under SL1's app timeout.
- **Blank-line / failed-push caveat:** In `process_log_file()`, empty lines (`not clean_line`) and failed HTTP pushes (non-`200`/`201`) do not increment `current_line_number`, which can cause the saved line offset to trail the physical line count when blank lines or transient ELK errors occur.

---

## Manual Maintenance

Run these commands on the target Linux host if you need to inspect or reset tracking:

```bash
# View current saved offset
cat /tmp/log_offsets/_var_log_mysql.log.offset

# Re-ship a log file from the beginning
echo 0 > /tmp/log_offsets/_var_log_mysql.log.offset

# Clear all saved offset files
rm -rf /tmp/log_offsets
```

---

## Author

- **Prasanna Kumar Vundaty** (Modified: `02/10/2026`)
