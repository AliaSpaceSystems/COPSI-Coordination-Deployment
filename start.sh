#!/bin/bash

echo "  *********************************************************************************"
echo "  *                                                                               *"
echo "  *                             Welcome to COPSI!                                 *"
echo "  *                                                                               *"
echo "  *********************************************************************************"

echo "  Starting COPSI..."

docker-compose up -d || { echo "docker-compose command not found. Trying with docker compose instead.."; docker compose up -d; }

return_code=$?

if [ $return_code -eq 0 ]; then
    echo "  Application started"

    echo "  You can check the application status by means of the following command:"
    echo "  docker ps"

    echo "  You can check the application logs by means of the following commands:"
    echo "  docker logs copsi-be -f"
    echo "  docker logs copsi-fe -f"
    echo "  docker logs copsi-db -f (only in case of dockerized DB)"   
else
    echo "  Application launching error!"
fi
