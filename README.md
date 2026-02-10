# Sciencelogic_Elk
Science logic does not allow you to install any thrid party (filebeat) like applications on to the server. This will help push the science logic logs to ELK for monitoring and alerting

#**<ins>SL1-to-ELK Log Shipper (Snippet Edition)</ins>**

## Overview
This project contains a Python-based Snippet Action designed for the ScienceLogic SL1 (Skylar One) platform. It performs two main tasks without requiring any agent installations on the target servers:

Metric Collection: Pulls the Top 5 CPU-consuming processes via SSH(testing SSH connectivity).

Log Shipping: Tails specific Linux log files, tracks the "last read" position using offset files, and ships new entries to an Elasticsearch (ELK) 9.x instance via HTTPS.

## 🛠 Prerequisites
SL1 Collector: Must have network visibility to the target server (Port 22) and the ELK server (Port 9200).

ELK Stack: Version 8.x or 9.x (Security enabled by default).

Permissions: The SSH user must have read access to the target log files (e.g., /var/log/auto_hr.log).

## 🚀 Setup & User Inputs
Before running the code, update the following variables in the "CONFIG" sections of the script:

1. ELK Connection (Target)
Update these to point to your Elasticsearch instance.
```
ELK_URL = "https://<YOUR_ELK_IP>:9200/sl1-logs/_doc"
ELK_USER = "<YOUR_USERNAME>"
ELK_PASS = "<YOUR_PASSWORD>"
2. Log Files (Source)
List the full paths of the log files you want to monitor on the remote Linux server.
linux_files = [
    '/var/log/auto_hq.log',
    '/var/log/another_custom_file.log'
]
```

3. SL1 Credentials
The script dynamically pulls SSH credentials from the SL1 platform using:

self.cred_details['cred_host']

self.cred_details['cred_user']

self.cred_details['cred_pwd']

Ensure your SL1 Credential is aligned with the device.

## 📖 Detailed Logic Explanation
How Log Shipping Works (The "Offset" System)
To avoid sending the same logs every time the snippet runs, the script uses Offset Tracking:

The Bookmark: On the remote server, a folder /tmp/sl1_offsets is created. Inside, a file stores the last line number read (e.g., 100).

The Extraction: The script uses sed -n '101,$p' to only fetch lines added after the bookmark.

The Push: Each new line is wrapped in a JSON payload and sent via requests.post to ELK.

The Update: Once the push is finished, the bookmark is updated to the new total line count.

## #Handling Security
HTTPS/SSL: The script uses verify=False to handle self-signed certificates common in internal ELK setups.

Auth: It uses HTTPBasicAuth for secure communication with the Elasticsearch API.

## 🧹 Manual Maintenance
If you need to reset the shipping progress on a target server:

Re-ship all logs: echo 0 > /tmp/offeset_storage_folder/offeset_storage_file.log.offset

Stop/Clear Tracking: rm -rf /tmp/offeset_storage_folder

## 📝 Author
Prasanna Kumar Vundaty:  Modified: 02/10/2026