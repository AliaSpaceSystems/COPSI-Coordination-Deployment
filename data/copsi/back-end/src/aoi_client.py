import requests
access_token_url = "https://keycloak.alia-space.ovh/realms/copsi-evo/protocol/openid-connect/token"
access_token_headers = {'Content-Type': 'application/x-www-form-urlencoded'}
access_token_body = {"username": "copsi-test-user",
        "password": "C0ps1Te5t-PW",
        "grant_type": "password",
        "client_id": "copsi-evo-client"
                     }

response = requests.post(access_token_url, data=access_token_body, headers=access_token_headers)

access_token = response.json()['access_token']

aoi_url = 'http://57.128.82.244:8093/process_aoi/'

aoi_headers = {'Authorization': f'Bearer {access_token}',
               'Content-Type': 'application/x-www-form-urlencoded'
               }

aoi_body = {}

aoi_response = requests.post(url=aoi_url, data=aoi_body, headers=aoi_headers)

print(aoi_response)
