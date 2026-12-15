#!/bin/bash
LOG=/Users/yfan/Desktop/bio-apple/bacterial_assembly/data/local_dev/logs/web-launchd-debug.log
{
  echo "==== $(date) ===="
  echo "uid=$(id -u) home=$HOME pwd=$(pwd)"
  echo "which bash=$(command -v bash) gunicorn=$(command -v gunicorn)"
  /Users/yfan/Desktop/bio-apple/bacterial_assembly/deploy/run_web_launchd.sh
  echo "exit=$?"
} >>"$LOG" 2>&1
