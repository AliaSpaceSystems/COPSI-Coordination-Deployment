#/usr/bin/bash
read -s -p "Inserisci la password per l'utente PostgreSQL copsi-evo: " PGPASSWORD
echo
export PGPASSWORD
echo "Uninstall existing instance of COPSI BE"
rm -rf ./copsi_be
echo "Copying service files"
mkdir ./copsi_be
cp -rf  $1/* ./copsi_be
echo "Creating python environment"
python3 -m venv ./copsi_be/.venv
source ./copsi_be/.venv/bin/activate
python3 -m pip install -r ./copsi_be/requirements.txt > /dev/null
deactivate
echo "Populating database"
psql --host 127.0.0.1 --port 5432 --user copsi-evo postgres < ./copsi_be/prepare_db.sql > /dev/null
psql --host 127.0.0.1 --port 5432 --user copsi-evo copsi_evo_config < ./copsi_be/copsi_config.sql > /dev/null
echo "Installation complete"
