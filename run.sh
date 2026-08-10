#!/bin/bash
# Wrapper script for launchd - loads env and runs monitor
cd /Users/kprusak/vinted-olx-monitor

# Load cookies from .env if it exists
if [ -f .env ]; then
    export $(cat .env | grep -v '^#' | xargs)
fi

/usr/bin/python3 monitor.py >> /Users/kprusak/vinted-olx-monitor/data/monitor.log 2>&1
