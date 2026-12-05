#!/bin/bash
cd /home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion
nohup /home/coeai/mindmesh/environments/mindmesh/bin/python3.13 -m uvicorn app.main:app --host 0.0.0.0 --port 8002 >> uvicorn_8002.log 2>&1 &
echo \$! > /home/coeai/mindmesh_copy/uvicorn_8002.pid
disown
