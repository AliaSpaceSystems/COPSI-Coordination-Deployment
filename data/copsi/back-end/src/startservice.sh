#!/bin/bash
source /home/stefano/copsi_dir/copsi_be/.venv/bin/activate
# uvicorn CopsiBackend:app --reload --host 0.0.0.0 --port 8092 --log-config log_config.yaml
uvicorn CopsiBackend:app --reload --host 0.0.0.0 --port 8092 --log-config log_config.yaml --root-path /api/copsi/prod
