import base64
import time
from abc import ABC, abstractmethod
from threading import Lock

from typing import Tuple

import requests
from multipledispatch import dispatch

import CopsiConfiguration
import logging
logger = logging.getLogger("copsi_be")


class AuthServiceNotKnownError(Exception):
    pass


class AuthenticationError(Exception):
    pass


class IdentificationServerConnector(ABC):
    """
    This abstract class is the connector with an authentication service
    """
    def __init__(self, _id: str, configuration: dict):
        """
        Constructor
        :param _id: Id of the authentication service
        :param configuration: A dictionary containing the configuration parameters
        """
        self._id = _id
        self._configuration = configuration
        self.authentication_type = 'Bearer'
        # self.__read_tokens()

    def _read_tokens(self):
        """
        Populate the instance with the cached authorization data
        :return:
        """
        tokens = CopsiConfiguration.ConfigurationHandler().read_idserver_tokens(self._id)
        # logger.debug(f"Tokens read: {tokens}")
        if tokens is None:
            raise AuthServiceNotKnownError(self._id)
        return tokens[0], tokens[1], tokens[2], tokens[3]
        # IdentificationServerConnector._access_token = tokens[0]
        # IdentificationServerConnector._refresh_token = tokens[1]
        # IdentificationServerConnector._access_token_expiration = tokens[2]
        # IdentificationServerConnector._refresh_token_expiration = tokens[3]

    @property
    def name(self) -> str:
        # logger.debug(self._configuration)
        return self._configuration['name']

    @abstractmethod
    def getAccessToken(self) -> str:
        """
        Abstract method to retrieve the access token
        :return: A string containing the access token
        """
        pass

    def login(self, username: str, password: str, client_id: str = None, client_secret: str = None) -> Tuple[str, str, float, float]:
        """
         Login in the identification server
         :return:
         """
        post_body = {
            "username": username,
            "password": password,
            "grant_type": "password",
            "client_id": client_id,
            "scope": "openid"
        }
        try:
            response = requests.post(url=self._configuration['end_point'],
                                     data=post_body)
            actual_url = response.history[0].url if response.history else response.url
            actual_headers = response.request.headers
            debug_curl_command = f'CURL FOR TESTING:\ncurl "{actual_url}"'
            for k, v in actual_headers.items():
                debug_curl_command += f' --header "{k}: {v}"'
            debug_curl_command += f"Body: {response.request.body}"
            logger.debug(f'AUTHENTICATION: CURL FOR TESTING:\n{debug_curl_command}')

        except requests.ConnectionError as e:
            logger.error(f"Connection refused: {str(e)}")
            raise AuthenticationError("Connection refused")
        if response.status_code != 200:
            logger.error(f"Error during authentication. Http error: {response.status_code}: {response.text}")
            raise AuthenticationError(f"Error during authentication.")
        # logger.debug(f"Authorization response: {response.json()}")
        access_token = response.json()['access_token']
        refresh_token = response.json()['refresh_token'] if 'refresh_token' in response.json().keys() else None
        expiration_timestamp = time.time() + int(response.json()['expires_in'])
        refresh_token_expiration_date = time.time() + int(
            response.json()['refresh_expires_in']) if 'refresh_expires_in' in response.json().keys() else None
        return access_token, refresh_token, expiration_timestamp, refresh_token_expiration_date

    def _login(self):
        """
        Login in the identification server
        :return:
        """
        access_token, refresh_token, expiration_timestamp, refresh_token_expiration_date = self.login(self._configuration['username'],
                                                                                                      self._configuration['password'],
                                                                                                      None if 'client_id' not in self._configuration else self._configuration['client_id'],
                                                                                                      None if 'client_secret' not in self._configuration else self._configuration['client_secret'])
        CopsiConfiguration.ConfigurationHandler().refresh_idserver_tokens(self._id,
                                                                          access_token,
                                                                          expiration_timestamp,
                                                                          refresh_token,
                                                                          refresh_token_expiration_date)

        # IdentificationServerConnector._access_token = access_token
        # IdentificationServerConnector._refresh_token = refresh_token
        # IdentificationServerConnector._access_token_expiration = expiration_timestamp
        # IdentificationServerConnector._refresh_token_expiration = refresh_token_expiration_date

    def _verify_token_validity(self):
        """
        Check if the access token is expired.
        A token is considered expired if the remaining time is less than 30 seconds or if there are no registered access token
        :return: A tuple containing two booleans: the first one if for the access_token and the second if for the refresh_token
        """
        _, _, access_token_expiration, refresh_token_expiration = self._read_tokens()
        if access_token_expiration == -1:
            return False, False
        access_token_expired = True if access_token_expiration is None else int(access_token_expiration) < round(time.time()) + 30
        refresh_token_expired = True if refresh_token_expiration is None else int(refresh_token_expiration) < round(time.time()) + 30

        return access_token_expired, refresh_token_expired


class BasicIdentificationServerConnector(IdentificationServerConnector):

    _lock = Lock()

    # def __init__(self, _id: str, configuration: dict):
    #     IdentificationServerConnector.__init__(self, _id, configuration)
    #     self._lock = Lock()

    """
    Specialization of the IdentificationServerConnector class to connect to AliaSpace Authentication service (KeyCloak)
    """
    def getAccessToken(self):
        """
        Return the data source access token
        :return: the data source access token
        """
        with BasicIdentificationServerConnector._lock:
            access_token_expired, refresh_token_expired = self._verify_token_validity()
            # TODO: insert the refresh mechanism
            if access_token_expired or refresh_token_expired:
                logger.debug("KKKKKKKKKKKKKKKKKKKKKKKKKKKKKKKKKKKK Token di autenticazione scaduto")
                self._login()
            access_token, _, _, _ = self._read_tokens()
            return access_token


class DummyIdentificationServerConnector(IdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector for a dummy connector.
    It is used when no authentication is required
    """
    def __init__(self, id: str, configuration: dict):
        IdentificationServerConnector.__init__(self, id, configuration)
        self.authentication_type = "Basic"

    def getAccessToken(self):
        return "DUMMY_KEY"


class SimpleCloudferroIdentificationServerConnector(IdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to the Basic Cloudferro service.
    It doesn't use an authentication service but create a Basic authentication token base upon username and password
    """
    def __init__(self, id: str, configuration: dict):
        IdentificationServerConnector.__init__(self, id, configuration)
        self.authentication_type = "Basic"

    def getAccessToken(self):
        return base64.b64encode(bytes(self._configuration['username'] + ":" + self._configuration['password'], 'utf-8')).decode()


class SimpleLTAS5PIdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to the Basic S5P LTA service.
    It doesn't use an authentication service but create a Basic authentication token base upon username and password
    """
    def __init__(self, id: str, configuration: dict):
        IdentificationServerConnector.__init__(self, id, configuration)
        self.authentication_type = "Basic"

    # def getAccessToken(self):
    #     return None

    def login(self, username: str, password: str, client_id: str = None, client_secret: str = None) -> Tuple[str, str, float, float]:
        access_token = base64.b64encode(bytes(username + ":" + password, 'utf-8')).decode()
        return access_token, '', -1, -1

    # def _verify_token_validity(self):
    #     return False, False


"""

Concrete Identification connectors

"""


class MockIdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to AliaSpace Authentication service (KeyCloak)
    """


class S2BIdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to S2B Authentication service
    """


class S2CIdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to S2C Authentication service
    """
    def login(self, username: str, password: str, client_id: str = None, client_secret: str = None) -> Tuple[str, str, float, float]:
        """
        Overriding of the basic login method. The call for token in this instance wants
        an additional parameter client_secret
        """
        post_body = {
            "username": username,
            "password": password,
            "client_id": client_id,
            "grant_type": "password",
            "client_secret": client_secret,
            "scope": "openid"
        }
        encoded_client_id = base64.b64encode(bytes(self._configuration['client_id']+":"+self._configuration['client_secret']+":", 'utf-8')).decode()
        try:
            response = requests.post(url=self._configuration['end_point'],
                                     data=post_body)
            actual_url = response.history[0].url if response.history else response.url
            actual_headers = response.request.headers
            debug_curl_command = f'CURL FOR TESTING:\ncurl "{actual_url}"'
            for k, v in actual_headers.items():
                debug_curl_command += f' --header "{k}: {v}"'
            # logger.debug(f'AUTHENTICATION: CURL FOR TESTING:\n{debug_curl_command}')
        except requests.ConnectionError as e:
            logger.error(f"Connection refused: {str(e)}")
            raise AuthenticationError("Connection refused")
        if response.status_code != 200:
            logger.error(f"Error during authentication. Http error: {response.status_code}")
            raise AuthenticationError(f"Error during authentication.")
        access_token = response.json()['access_token']
        refresh_token = response.json()['refresh_token'] if 'refresh_token' in response.json().keys() else None
        expiration_timestamp = time.time() + response.json()['expires_in']
        refresh_token_expiration_date = time.time() + response.json()['refresh_expires_in'] if 'refresh_expires_in' in response.json().keys() else None

        return access_token, refresh_token, expiration_timestamp, refresh_token_expiration_date


class S3AIdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to S3A Authentication service
    """


class CloudferroIdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to CLOUDFERRO Authentication service
    """



class CDSEIdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to CDSE Authentication service
    """

class S1DIdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to S1D Authentication service
    """


class S3BIdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to S3B Authentication service
    """
    def login(self, username: str, password: str, client_id: str = None, client_secret: str = None) -> Tuple[str, str, float, float]:
        """
        Overriding of the basic login method. The call for token in this instance wants the client id in the header
        with parameter Authorizazion: basic ENCODED CLIENT ID
        where the client id is based64 encoded
        """
        post_body = {
            "username": username,
            "password": password,
            "grant_type": "password",
        }
        encoded_client_id = base64.b64encode(bytes(self._configuration['client_id']+":", 'utf-8')).decode()
        # logger.debug(f"Encoded access_client: {encoded_client_id}")
        try:
            response = requests.post(url=self._configuration['end_point'],
                                     data=post_body, headers={
                                        'Authorization': f'Basic {encoded_client_id}',
                                        'Content-Type': 'application/x-www-form-urlencoded'
                                    })
            actual_url = response.history[0].url if response.history else response.url
            actual_headers = response.request.headers
            debug_curl_command = f'CURL FOR TESTING:\ncurl "{actual_url}"'
            for k, v in actual_headers.items():
                debug_curl_command += f' --header "{k}: {v}"'
            debug_curl_command += f"Body: {response.request.body}"
            # logger.debug(f'AUTHENTICATION: CURL FOR TESTING:\n{debug_curl_command}')
        except requests.ConnectionError as e:
            logger.error(f"Connection refused: {str(e)}")
            raise AuthenticationError("Connection refused")
        if response.status_code != 200:
            logger.error(f"Error during authentication. Http error: {response.status_code}")
            raise AuthenticationError(f"Error during authentication.")
        access_token = response.json()['access_token']
        refresh_token = response.json()['refresh_token']
        expiration_timestamp = time.time() + response.json()['expires_in']
        refresh_token_expiration_date = time.time() + response.json()['refresh_expires_in']
        return access_token, refresh_token, expiration_timestamp, refresh_token_expiration_date


class S1AIdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to S1A Authentication service
    """
    def login(self, username: str, password: str, client_id: str = None, client_secret: str = None) -> Tuple[str, str, float, float]:
        """
        Overriding of the basic login method. The call for token in this instance wants the client id in the header
        with parameter Authorizazion: basic ENCODED CLIENT ID
        where the client id is based64 encoded
        """
        post_body = {
            "username": username,
            "password": password,
            "grant_type": "password",
        }
        encoded_client_id = base64.b64encode(bytes(client_id+":", 'utf-8')).decode()
        # logger.debug(f"Encoded access_client: {encoded_client_id}")
        try:
            response = requests.post(url=self._configuration['end_point'],
                                     data=post_body, headers={
                                        'Authorization': f'Basic {encoded_client_id}',
                                        'Content-Type': 'application/x-www-form-urlencoded'
                                    })
            actual_url = response.history[0].url if response.history else response.url
            actual_headers = response.request.headers
            debug_curl_command = f'CURL FOR TESTING:\ncurl "{actual_url}"'
            for k, v in actual_headers.items():
                debug_curl_command += f' --header "{k}: {v}"'
            debug_curl_command += f" -- Body: {response.request.body}"
            # logger.debug(f'AUTHENTICATION: CURL FOR TESTING:\n{debug_curl_command}')
        except requests.ConnectionError as e:
            logger.error(f"Connection refused: {str(e)}")
            raise AuthenticationError("Connection refused")
        if response.status_code != 200:
            logger.error(f"Error during authentication. Http error: {response.status_code}: {response.text}")
            raise AuthenticationError(f"Error during authentication.")
        # logger.debug(f"Response from auth server: {response.json()}")
        access_token = response.json()['access_token']
        refresh_token = response.json()['refresh_token']
        expiration_timestamp = time.time() + response.json()['expires_in']
        refresh_token_expiration_date = time.time() + response.json()['refresh_expires_in']
        return access_token, refresh_token, expiration_timestamp, refresh_token_expiration_date


class S1CSercoIdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to S1A Authentication service
    """
    def login(self, username: str, password: str, client_id: str = None, client_secret: str = None) -> Tuple[str, str, float, float]:
        """
        Overriding of the basic login method. The call for token in this instance wants the client id in the header
        with parameter Authorizazion: basic ENCODED CLIENT ID
        where the client id is based64 encoded
        """
        post_body = {
            "username": username,
            "password": password,
            "grant_type": "password",
        }
        encoded_client_id = base64.b64encode(bytes(client_id+":", 'utf-8')).decode()
        # logger.debug(f"Encoded access_client: {encoded_client_id}")
        try:
            response = requests.post(url=self._configuration['end_point'],
                                     data=post_body, headers={
                                        'Authorization': f'Basic {encoded_client_id}',
                                        'Content-Type': 'application/x-www-form-urlencoded'
                                    })
            actual_url = response.history[0].url if response.history else response.url
            actual_headers = response.request.headers
            debug_curl_command = f'CURL FOR TESTING:\ncurl "{actual_url}"'
            for k, v in actual_headers.items():
                debug_curl_command += f' --header "{k}: {v}"'
            debug_curl_command += f" -- Body: {response.request.body}"
            logger.debug(f'AUTHENTICATION: CURL FOR TESTING:\n{debug_curl_command}')
        except requests.ConnectionError as e:
            logger.error(f"Connection refused: {str(e)}")
            raise AuthenticationError("Connection refused")
        if response.status_code != 200:
            logger.error(f"Error during authentication. Http error: {response.status_code}: {response.text}")
            raise AuthenticationError(f"Error during authentication.")
        # logger.debug(f"Response from auth server: {response.json()}")
        access_token = response.json()['access_token']
        refresh_token = response.json()['refresh_token']
        expiration_timestamp = time.time() + response.json()['expires_in']
        refresh_token_expiration_date = time.time() + response.json()['refresh_expires_in']
        return access_token, refresh_token, expiration_timestamp, refresh_token_expiration_date


class S5PIdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to S5P Authentication service
    """
    def login(self, username: str, password: str, client_id: str = None, client_secret: str = None) -> Tuple[str, str, float, float]:
        """
        Overriding of the basic login method. The call for token in this instance wants the username and password in the
        following format: "username:password"
        the string must be base64 encoded and put in the header in
        Authentication: Basic CREDENTIALS
        In the body of the call we must put only one static parameter:
        grant_type: client_credentials

        No client_id needed

        """
        post_body = {
            "grant_type": "client_credentials"
        }
        credentials = f"S5P\{username}:{password}"
        encoded_credentials = base64.b64encode(bytes(credentials, 'utf-8')).decode()
        try:
            response = requests.post(url=self._configuration['end_point'],
                                     data=post_body, headers={
                                        'Authorization': f'Basic {encoded_credentials}',
                                        'Content-Type': 'application/x-www-form-urlencoded'
                                    })
            actual_url = response.history[0].url if response.history else response.url
            actual_headers = response.request.headers
            debug_curl_command = f'CURL FOR TESTING:\ncurl "{actual_url}"'
            for k, v in actual_headers.items():
                debug_curl_command += f' --header "{k}: {v}"'
            # logger.debug(f'AUTHENTICATION: CURL FOR TESTING:\n{debug_curl_command}')
        except requests.ConnectionError as e:
            logger.error(f"Connection refused: {str(e)}")
            raise AuthenticationError("Connection refused")
        if response.status_code != 200:
            logger.error(f"Error during authentication. Http error: {response.status_code}")
            raise AuthenticationError(f"Error during authentication.")
        access_token = response.json()['access_token']
        refresh_token = response.json()['refresh_token'] if 'refresh_token' in response.json().keys() else None
        expiration_timestamp = time.time() + response.json()['expires_in']
        refresh_token_expiration_date = time.time() + response.json()['refresh_expires_in'] if 'refresh_expires_in' in response.json().keys() else None
        return access_token, refresh_token, expiration_timestamp, refresh_token_expiration_date


class S2AIdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to S2A Authentication service
    """
    def login(self, username: str, password: str, client_id: str = None, client_secret: str = None) -> Tuple[str, str, float, float]:
        """
        Overriding of the basic login method. The call for token in this instance wants
        an additional parameter client_secret
        """
        post_body = {
            "username": username,
            "password": password,
            "client_id": self._configuration['client_id'],
            "grant_type": "password",
            "client_secret": self._configuration['client_secret'],
            "scope": "openid"
        }
        encoded_client_id = base64.b64encode(bytes(self._configuration['client_id']+":"+self._configuration['client_secret']+":", 'utf-8')).decode()
        try:
            response = requests.post(url=self._configuration['end_point'],
                                     data=post_body)
            actual_url = response.history[0].url if response.history else response.url
            actual_headers = response.request.headers
            debug_curl_command = f'CURL FOR TESTING:\ncurl "{actual_url}"'
            for k, v in actual_headers.items():
                debug_curl_command += f' --header "{k}: {v}"'
            # logger.debug(f'AUTHENTICATION: CURL FOR TESTING:\n{debug_curl_command}')
        except requests.ConnectionError as e:
            logger.error(f"Connection refused: {str(e)}")
            raise AuthenticationError("Connection refused")
        if response.status_code != 200:
            logger.error(f"Error during authentication. Http error: {response.status_code}")
            raise AuthenticationError(f"Error during authentication.")
        access_token = response.json()['access_token']
        refresh_token = response.json()['refresh_token'] if 'refresh_token' in response.json().keys() else None
        expiration_timestamp = time.time() + response.json()['expires_in']
        refresh_token_expiration_date = time.time() + response.json()['refresh_expires_in'] if 'refresh_expires_in' in response.json().keys() else None
        return access_token, refresh_token, expiration_timestamp, refresh_token_expiration_date


class ACRIIdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to ACRI Authentication service
    """


class WERUMIdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to WERUM Authentication service
    """


class EXPRIVIAS1IdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to EXPRIVIA S1 Authentication service
    """


class EXPRIVIAS2IdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to EXPRIVIA S2 Authentication service
    """


class EXPRIVIAS3IdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to EXPRIVIA S3 Authentication service
    """


class S1CWERUMREFIdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to WERUM S1C Authentication service
    """
    def login(self, username: str, password: str, client_id: str = None, client_secret: str = None) -> Tuple[str, str, float, float]:
        """
        Overriding of the basic login method. The call for token in this instance wants
        an additional parameter client_secret
        """
        post_body = {
            "username": username,
            "password": password,
            "client_id": client_id,
            "grant_type": "password",
            "client_secret": client_secret,
            "scope": "openid"
        }
        logger.debug(post_body)
        try:
            response = requests.post(url=self._configuration['end_point'],
                                     data=post_body)
            actual_url = response.history[0].url if response.history else response.url
            actual_headers = response.request.headers
            debug_curl_command = f'CURL FOR TESTING:\ncurl "{actual_url}"'
            for k, v in actual_headers.items():
                debug_curl_command += f' --header "{k}: {v}"'
            debug_curl_command += f"Body: {response.request.body}"
            logger.debug(f'AUTHENTICATION: CURL FOR TESTING:\n{debug_curl_command}')
        except requests.ConnectionError as e:
            logger.error(f"Connection refused: {str(e)}")
            raise AuthenticationError("Connection refused")
        if response.status_code != 200:
            logger.error(f"Error during authentication. Http error: {response.status_code}")
            raise AuthenticationError(f"Error during authentication.")
        access_token = response.json()['access_token']
        refresh_token = response.json()['refresh_token'] if 'refresh_token' in response.json().keys() else None
        expiration_timestamp = time.time() + response.json()['expires_in']
        refresh_token_expiration_date = time.time() + response.json()['refresh_expires_in'] if 'refresh_expires_in' in response.json().keys() else None

        return access_token, refresh_token, expiration_timestamp, refresh_token_expiration_date


class S1CWERUMOPEIdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to WERUM S1C Authentication service
    """
    def login(self, username: str, password: str, client_id: str = None, client_secret: str = None) -> Tuple[str, str, float, float]:
        """
        Overriding of the basic login method. The call for token in this instance wants
        an additional parameter client_secret
        """
        post_body = {
            "username": username,
            "password": password,
            "client_id": client_id,
            "grant_type": "password",
            "client_secret": client_secret,
            "scope": "openid"
        }
        logger.debug(post_body)
        try:
            response = requests.post(url=self._configuration['end_point'],
                                     data=post_body)
            actual_url = response.history[0].url if response.history else response.url
            actual_headers = response.request.headers
            debug_curl_command = f'CURL FOR TESTING:\ncurl "{actual_url}"'
            for k, v in actual_headers.items():
                debug_curl_command += f' --header "{k}: {v}"'
            debug_curl_command += f"Body: {response.request.body}"
            logger.debug(f'AUTHENTICATION: CURL FOR TESTING:\n{debug_curl_command}')
        except requests.ConnectionError as e:
            logger.error(f"Connection refused: {str(e)}")
            raise AuthenticationError("Connection refused")
        if response.status_code != 200:
            logger.error(f"Error during authentication. Http error: {response.status_code}")
            raise AuthenticationError(f"Error during authentication.")
        access_token = response.json()['access_token']
        refresh_token = response.json()['refresh_token'] if 'refresh_token' in response.json().keys() else None
        expiration_timestamp = time.time() + response.json()['expires_in']
        refresh_token_expiration_date = time.time() + response.json()['refresh_expires_in'] if 'refresh_expires_in' in response.json().keys() else None

        return access_token, refresh_token, expiration_timestamp, refresh_token_expiration_date


class S3BTPZIdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to S3B prip Telespazio Authentication service
    """
    """
    Specialization of the IdentificationServerConnector class to connect to WERUM S1C Authentication service
    """
    def login(self, username: str, password: str, client_id: str = None, client_secret: str = None) -> Tuple[str, str, float, float]:
        """
        Overriding of the basic login method. The call for token in this instance wants
        an additional parameter client_secret
        """
        post_body = {
            "username": username,
            "password": password,
            "client_id": client_id,
            "grant_type": "password",
            "client_secret": client_secret
        }
        logger.debug(post_body)
        try:
            response = requests.post(url=self._configuration['end_point'],
                                     data=post_body)
            actual_url = response.history[0].url if response.history else response.url
            actual_headers = response.request.headers
            debug_curl_command = f'CURL FOR TESTING:\ncurl "{actual_url}"'
            for k, v in actual_headers.items():
                debug_curl_command += f' --header "{k}: {v}"'
            debug_curl_command += f"Body: {response.request.body}"
            logger.debug(f'AUTHENTICATION: CURL FOR TESTING:\n{debug_curl_command}')
        except requests.ConnectionError as e:
            logger.error(f"Connection refused: {str(e)}")
            raise AuthenticationError("Connection refused")
        if response.status_code != 200:
            logger.error(f"Error during authentication. Http error: {response.status_code}")
            raise AuthenticationError(f"Error during authentication.")
        access_token = response.json()['access_token']
        refresh_token = response.json()['refresh_token'] if 'refresh_token' in response.json().keys() else None
        expiration_timestamp = time.time() + response.json()['expires_in']
        refresh_token_expiration_date = time.time() + response.json()['refresh_expires_in'] if 'refresh_expires_in' in response.json().keys() else None

        return access_token, refresh_token, expiration_timestamp, refresh_token_expiration_date


class AuxipIdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to AUXIP Authentication service
    """
    def login(self, username: str, password: str, client_id: str = None, client_secret: str = None) -> Tuple[str, str, float, float]:
        """
        Overriding of the basic login method. The call for token in this instance wants
        an additional parameter client_secret
        """
        post_body = {
            "username": username,
            "password": password,
            "client_id": client_id,
            "grant_type": "password",
            "client_secret": client_secret,
            "scope": "openid"
        }
        logger.debug(post_body)
        try:
            response = requests.post(url=self._configuration['end_point'],
                                     data=post_body)
            actual_url = response.history[0].url if response.history else response.url
            actual_headers = response.request.headers
            debug_curl_command = f'CURL FOR TESTING:\ncurl "{actual_url}"'
            for k, v in actual_headers.items():
                debug_curl_command += f' --header "{k}: {v}"'
            debug_curl_command += f"Body: {response.request.body}"
            logger.debug(f'AUTHENTICATION: CURL FOR TESTING:\n{debug_curl_command}')
        except requests.ConnectionError as e:
            logger.error(f"Connection refused: {str(e)}")
            raise AuthenticationError("Connection refused")
        if response.status_code != 200:
            logger.error(f"Error during authentication. Http error: {response.status_code}")
            raise AuthenticationError(f"Error during authentication.")
        access_token = response.json()['access_token']
        refresh_token = response.json()['refresh_token'] if 'refresh_token' in response.json().keys() else None
        expiration_timestamp = time.time() + response.json()['expires_in']
        refresh_token_expiration_date = time.time() + response.json()['refresh_expires_in'] if 'refresh_expires_in' in response.json().keys() else None

        return access_token, refresh_token, expiration_timestamp, refresh_token_expiration_date


class ReproIdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to REPRO Authentication service
    """
    def __init__(self, _id: str, configuration: dict):
        IdentificationServerConnector.__init__(self, _id, configuration)
        self.authentication_type = 'Basic'

    def login(self,username: str,password: str,client_id: str = None,client_secret: str = None) -> Tuple[
        str,str,float,float]:
        """
        Overriding of the basic login method. It creates the parameter to pass to a Basic authentication
        """
        access_token = base64.b64encode(bytes(username + ":" + password, 'utf-8')).decode()
        return access_token, '', -1, -1


class GSSIdentificationServerConnector(BasicIdentificationServerConnector):
    """
    Specialization of the IdentificationServerConnector class to connect to GSS Authentication service
    """
    def login(self, username: str, password: str, client_id: str = None, client_secret: str = None) -> Tuple[str, str, float, float]:
        """
        Overriding of the basic login method.
        """
        post_body = {
            "username":username,
            "password":password,
            "client_id":client_id,
            "grant_type":"password",
            "scope":"openid profile roles"
        }
        logger.debug(post_body)
        try:
            response = requests.post(url=self._configuration['end_point'],
                                     data=post_body)
            actual_url = response.history[0].url if response.history else response.url
            actual_headers = response.request.headers
            debug_curl_command = f'CURL FOR TESTING:\ncurl "{actual_url}"'
            for k,v in actual_headers.items():
                debug_curl_command += f' --header "{k}: {v}"'
            debug_curl_command += f"Body: {response.request.body}"
            logger.debug(f'AUTHENTICATION: CURL FOR TESTING:\n{debug_curl_command}')
        except requests.ConnectionError as e:
            logger.error(f"Connection refused: {str(e)}")
            raise AuthenticationError("Connection refused")
        if response.status_code != 200:
            logger.error(f"Error during authentication. Http error: {response.status_code}")
            raise AuthenticationError(f"Error during authentication.")
        access_token = response.json()['access_token']
        refresh_token = response.json()['refresh_token'] if 'refresh_token' in response.json().keys() else None
        expiration_timestamp = time.time() + response.json()['expires_in']
        refresh_token_expiration_date = time.time() + response.json()[
            'refresh_expires_in'] if 'refresh_expires_in' in response.json().keys() else None

        return access_token,refresh_token,expiration_timestamp,refresh_token_expiration_date

