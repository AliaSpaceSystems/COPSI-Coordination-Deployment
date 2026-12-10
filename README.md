<img src="https://github.com/AliaSpaceSystems/COPSI-Coordination-Deployment/blob/main/COPSI_logo_black.svg" width=250>

# The Graphical User Interface for Copernicus Space Components - Coordination version

Deployment package

## Requirements

- Docker with Compose (either the `docker compose` plugin or the legacy `docker-compose`)

## Installation

```bash
sudo ./install.sh <version>      # e.g. sudo ./install.sh 1.1.0
```

This copies the front-end configuration files from `data/copsi/front-end/config/` to
`/data/copsi-ocs-<version>/front-end/config/` and writes a `.env` file used by Docker Compose.
If a configuration already exists, it is backed up before being overwritten.
The same version also selects the Docker image tag (`aliaspace/copsi_fe:<version>`).

The base folder can be changed by editing `DATA_FOLDER` at the top of `install.sh`.

## Start / Stop

```bash
./start.sh    # docker compose up -d
./stop.sh     # docker compose down
```

The front-end is then available at `http://127.0.0.1:8085`.
