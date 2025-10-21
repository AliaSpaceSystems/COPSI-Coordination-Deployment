import json
import time
from typing import List, Tuple

import psycopg
from jproperties import Properties
import logging

from psycopg import sql
from psycopg_pool import ConnectionPool

logger = logging.getLogger("copsi_be")


class ConfigurationError(Exception):
    pass


class DataSourceNotKnownError(Exception):
    pass

class QuantumHandler:
    def __init__(self, size: int):
        self.__size: int = size

    def calculate_quantum(self, value: int) -> int:
        """
        Calculate the quantum of an element
        :param value: The element itself
        :param quantum_size: The size of a quantum
        :return: The quantum of the inserted element
        """
        return int(value / self.__size)

    def get_quantum_borders(self, quantum: int) -> Tuple[int, int]:
        """
        Ger the frst element of a quantum
        :param quantum: The quantum
        :param quantum_size: The size of the quantum
        :return: The first element of the quantum
        """
        return quantum * self.__size, quantum * self.__size + self.__size - 1


class PostponedProcess:
    def __init__(self,
                 id: int,
                 datastrip_id: str,
                 datasource: str,
                 aoi: dict,
                 start_date: str,
                 end_date: str,
                 aoi_name,
                 attempts: int,
                 process_id: str,
                 force_execution: bool):
        self.id = id
        self.datastrip_id = datastrip_id
        self.datasource = datasource
        self.aoi = aoi
        self.start_date = start_date
        self.end_date = end_date
        self.aoi_name = aoi_name
        self.attempts = attempts
        self.process_id = process_id
        self.force_execution = force_execution

    def __str__(self):
        return f"""
Id: {self.id}
Datastrip id: {self.datastrip_id}
Datasource: {self.datasource}
AOI Name: {self.aoi_name}
AOI: {self.aoi}
Start date: {self.start_date}
End date: {self.end_date}
Attempts: {self.attempts}
"""


class AOI:
    def __init__(self, name: str = None, coordinates: List[List[List[float]]] = None):
        self.name = name
        self.coordinates = coordinates


    def __str__(self):
        return f"Name: {self.name}\nCoordinates: {self.coordinates}"


class QuickLook:
    """
    Quicklook class. It contains the QL id, the unique database id and the image buffer
    """
    def __init__(self, packet_id: str, image_b64: str, unique_id: int = None):
        self.__packet_id = packet_id
        self.__image_b64 = image_b64
        self.__unique_id = unique_id

    @property
    def packet_id(self):
        return self.__packet_id

    @packet_id.setter
    def packet_id(self, value):
        self.__packet_id = value

    @property
    def image_b64(self):
        return self.__image_b64

    @image_b64.setter
    def image_b64(self, value):
        self.__image_b64 = value

    @property
    def unique_id(self):
        return self.__unique_id

    @unique_id.setter
    def unique_id(self, value):
        self.__unique_id = value

    def __str__(self):
        return f"QuickLook: packet_id={self.packet_id}, unique_id={self.unique_id}"


class ResponseItem:
    """
    Single item  class. It contains the database unique id and the body of the response
    """
    def __init__(self, body: str, id: int = None):
        self.__id = id
        self.__body = body

    @property
    def id(self):
        return self.__id

    @id.setter
    def id(self, value):
        self.__id = value

    @property
    def body(self):
        return self.__body

    @body.setter
    def body(self, value):
        self.__body = value


class Response:
    """
    Response class.
    """
    def __init__(self, datasource: str, responses: dict, error: str | None, error_code: int | None, total: int, quicklooks: List[QuickLook] = None, id: int | None = None):
        if quicklooks is None:
            quicklooks = list()
        self.__datasource = datasource
        self.__responses = responses
        self.__error = error
        self.__error_code = error_code
        self.__total = total
        self.__id = id
        self.__quicklooks = quicklooks

    @property
    def datasource(self):
        return self.__datasource

    @datasource.setter
    def datasource(self, value):
        self.__datasource = value

    @property
    def json_response(self):
        return self.__responses

    @json_response.setter
    def json_response(self, value):
        self.__responses = value

    @property
    def error(self):
        return self.__error

    @error.setter
    def error(self, value):
        self.__error = value

    @property
    def error_code(self):
        return self.__error_code

    @error_code.setter
    def error_code(self, value):
        self.__error_code = value

    @property
    def total(self):
        return self.__total

    @total.setter
    def total(self, value):
        self.__total = value

    @property
    def id(self):
        return self.__id

    @id.setter
    def id(self, value):
        self.__id = value

    @property
    def quicklooks(self):
        return self.__quicklooks

    @quicklooks.setter
    def quicklooks(self, value):
        self.__quicklooks = value

    def __str__(self):
        return f"Response: datasource={self.datasource}, json_response={self.json_response}, error={self.error}, error_code={self.error_code}, total={self.total}, id={self.id}, quicklooks={[str(qv) for qv in self.quicklooks]}"


class Session:
    """
    Session class
    """
    def __init__(self, user_id: str,
                 session_id: str,
                 request: dict,
                 error: str | None,
                 error_code: int | None,
                 responses: List[Response] = None,
                 id: int | None = None):
        self.__id: int | None = id
        self.__user_id: str = user_id
        self.__session_id: str = session_id
        self.__error: str = error
        self.__error_code: int | None = error_code
        self.__responses: List[Response] | None = responses
        self.__request: dict = request

    @property
    def id(self):
        return self.__id

    @id.setter
    def id(self, value):
        self.__id = value

    @property
    def request(self):
        return self.__request

    @request.setter
    def request(self, value):
        self.__request = value

    @property
    def user_id(self):
        return self.__user_id

    @user_id.setter
    def user_id(self, value):
        self.__user_id = value

    @property
    def session_id(self):
        return self.__session_id

    @session_id.setter
    def session_id(self, value):
        self.__session_id = value

    @property
    def error(self):
        return self.__error

    @error.setter
    def error(self, value):
        if value == '':
            value = None
        self.__error = value

    @property
    def error_code(self):
        return self.__error_code

    @error_code.setter
    def error_code(self, value):
        if value == '':
            value = 0
        self.__error_code = value

    @property
    def responses(self):
        return self.__responses

    @responses.setter
    def responses(self, value):
        self.__responses = value

    def __str__(self):
        return f"Session: id={self.id}, user_id={self.user_id}, session_id={self.session_id}, error={self.error}, error_code={self.error_code}, responses={[str(res) for res in self.responses]}"


class ConfigurationHandler:

    __username = None
    __password = None
    __dbname = None
    __hostname = None
    __post = None
    __pool = None

    """
    This class id the bridge between the software and the database.
    It creates a singleton instance and try to maintain an open connection with the database.
    """
    def __new__(cls):
        configs = Properties()
        with open('copsi_be.config', 'rb') as config_file:
            configs.load(config_file)
        ConfigurationHandler.__username = configs.get("db_username").data
        ConfigurationHandler.__password = configs.get("db_password").data
        ConfigurationHandler.__dbname = configs.get("db_name").data
        ConfigurationHandler.__hostname = configs.get("db_hostname").data
        ConfigurationHandler.__post = configs.get("db_port").data
        connection_string = (f'host={ConfigurationHandler.__hostname} port={ConfigurationHandler.__post} dbname={ConfigurationHandler.__dbname} user={ConfigurationHandler.__username} '
                             f'password={ConfigurationHandler.__password}')
        ConfigurationHandler.__pool = ConnectionPool(conninfo=connection_string, min_size=4, max_size=4)

        if not hasattr(cls, 'instance'):
            cls.instance = super(ConfigurationHandler, cls).__new__(cls)
        return cls.instance

    def __connect(self):
        """
        Open a connection with the database
        :return: A connection handler
        """
        conn = None
        while True:
            try:
                conn = ConfigurationHandler.__pool.getconn()
            except Exception as ex:
                if str(ex) == "connection pool exhausted":
                    time.sleep(0.1)
                else:
                    raise ex
            else:
                break
        return conn

    def __release_connection(self, conn):
        if conn is not None:
            try:
                ConfigurationHandler.__pool.putconn(conn)
            except Exception as ex:
                raise ex


    def read_configuration(self) -> dict:
        """
        Return the app configuration
        :return: A dictionary containing the configuration parameters of the application
        """
        try:
            with self.__pool.connection() as conn:
                result = None
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL("SELECT token_url, authorization_url, refresh_url, certificates_url  FROM {};")
                        .format(sql.Identifier('configuration')),
                        [])
                    res = cur.fetchall()
                    for record in res:
                        result = record
        except Exception as e:
            logger.error(f"Error while reading configuration: {str(e)}")
            raise ConfigurationError(f"Error while reading configuration")
        return result

    def getIdServerConfiguration(self, id: str) -> dict:
        """
        Return the configuration of an identification service.
        :param id: The id of the authentication service
        :return:  A dictionary containing the configuration parameters of the authentication service
        """
        return self.__retrieve_idserver_configuration_json(id)

    def getDataSourceConfiguration(self, id: str) -> dict:
        """
        Returns the configuration of a datasource
        :param id: The id of the datasource
        :return:  A dictionary containing the configuration parameters of the datasource
        """

        return self.__retrieve_datasource_configuration(id)

    def refresh_idserver_tokens(self, id: str,
                                access_token: str,
                                access_token_expiration: str,
                                refresh_token: str,
                                refresh_token_expiration: str):
        """
        Update the cached authentication data for a specific authentication service
        :param id: The is of the authentication service
        :param access_token: The access token
        :param access_token_expiration: The expiration date of the access token
        :param refresh_token: The refresh token
        :param refresh_token_expiration: The expiration date of the refresh token
        :return:
        """

        # logger.debug(f"INPUT PARAMETERS: {id}, {access_token}, {access_token_expiration}, {refresh_token},  {refresh_token_expiration}")

        try:
            with self.__pool.connection() as conn:
                refresh_token_value = f"'{refresh_token}'" if refresh_token is not None else "null"
                refresh_token_expiration_value = f"{int(refresh_token_expiration)}" if refresh_token_expiration is not None else None
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL("UPDATE {} set access_token = %s, refresh_token = %s, access_token_expiration=%s, refresh_token_expiration=%s where id = %s;")
                        .format(sql.Identifier('identification_server')),
                        [access_token, refresh_token_value, int(access_token_expiration), refresh_token_expiration_value, id])
                    conn.commit()
        except Exception as e:
            logger.error(f"Error while refreshing tokens for {id}: {str(e)}")
            raise ConfigurationError(f"Error while refreshing tokens for {id}")

    def read_idserver_tokens(self, id: str) -> tuple:
        """
        Read the authentication data of an authentication service from the cache
        :param id: The id of the authentication service
        :return: A tuple containing the authentication data in the following order: access token, refresh token, access token expiration date, refresh token expiration date
        """
        try:
            with self.__pool.connection() as conn:
                result = None
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL("SELECT access_token, refresh_token, access_token_expiration, refresh_token_expiration FROM {} where id = %s;")
                        .format(sql.Identifier('identification_server')),
                        [id])
                    res = cur.fetchall()
                    for record in res:
                        result = record
        except Exception as e:
            logger.error(f"Error reading tokens for {id}: {str(e)}")
            raise ConfigurationError(f"Error reading tokens for {id}")
        return result

    def get_allowed_missions(self, datasource):
        """
        Returns the missions available to a specific datasource
        :param datasource: The datasource
        :return: A tuple containing the ids of the available missions
        """
        try:
            with self.__pool.connection() as conn:
                result = list()
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL("SELECT sentinel from {} where datasource=%s")
                        .format(sql.Identifier('datasource_sentinel')),
                        [datasource])
                    res = cur.fetchall()
                    for record in res:
                        result.append(record[0])
        except Exception as e:
            logger.error(f"Error reading allowed missions for  {datasource}: {str(e)}")
            raise ConfigurationError(f"Error reading allowed missions for  {datasource}")
        return result

    def get_allowed_datasources(self, user_id: str) -> list:
        """
        Returns the available data sources
        :param user_id: The user id
        :return: A tuple containing the ids of the available data sources
        """
        try:
            with self.__pool.connection() as conn:
                result = list()
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL("SELECT label from {} where not is_slave")
                        .format(sql.Identifier('datasource_view')),
                        [])
                    res = cur.fetchall()
                    for record in res:
                        result.append(record[0])
        except Exception as e:
            logger.error(f"Error reading allowed datasources for {user_id}: {str(e)}")
            raise ConfigurationError(f"Error reading allowed datasources for {user_id}")
        return result

    def get_processor_configuration(self, id: str) -> dict | None:
        """
        Read the configuration json of an authorization service from the database
        :param id: The is of the authorization service
        :return: A dictionary containing the authorization service configuration parameters. None if the id is not registered
        """
        try:
            with self.__pool.connection() as conn:
                result = None
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL("SELECT configuration FROM {} where id = %s;")
                        .format(sql.Identifier('processor_configuration')),
                        [id])
                    res = cur.fetchone()
                    if res is None:
                        return None
                    for record in res:
                        result = record
        except Exception as e:
            logger.error(f"Error while reading processor configuration for {id}: {str(e)}")
            raise ConfigurationError(f"Error while reading processor configuration for {id}")
        return result

    def __retrieve_idserver_configuration_json(self, id: str) -> dict | None:
        """
        Read the configuration json of an authorization service from the database
        :param id: The is of the authorization service
        :return: A dictionary containing the authorization service configuration parameters. None if the id is not registered
        """
        try:
            with self.__pool.connection() as conn:
                result = None
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL("SELECT configuration FROM {} where id = %s;")
                        .format(sql.Identifier('identification_server')),
                        [id])
                    res = cur.fetchone()
                    if res is None:
                        return None
                    for record in res:
                        result = record
        except Exception as e:
            logger.error(f"Error while reading identification server configuration for {id}: {str(e)}")
            raise ConfigurationError(f"Error while reading identification server configuration for {id}")
        return result

    def read_email_server_configuration(self, id: str) -> dict | None:
        """
        Read the configuration json of an email server from the database
        :param id: The is of the email service
        :return: A dictionary containing the email service configuration parameters. None if the id is not registered
        """
        try:
            with self.__pool.connection() as conn:
                result = None
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL("SELECT configuration FROM {} where id = %s;")
                        .format(sql.Identifier('email_server_configuration')),
                        [id])
                    res = cur.fetchone()
                    if res is None:
                        return None
                    for record in res:
                        result = record
        except Exception as e:
            logger.error(f"Error while reading email server configuration for {id}: {str(e)}")
            raise ConfigurationError(f"Error while reading email server configuration for {id}")
        return result

    def get_metadatasource_configuration(self, datasource: str):
        try:
            with self.__pool.connection() as conn:
                result = None
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL("SELECT is_master, is_slave FROM {} where id = %s")
                        .format(sql.Identifier('datasource_view')),
                        [datasource])
                    res = cur.fetchall()
                    if res is None:
                        return None
                    for record in res:
                        result = record
        except Exception as e:
            logger.error(f"Error while reading data source configuration for {id}: {str(e)}")
            raise ConfigurationError(f"Error while reading data source configuration for {id}")
        return result

    def get_label_from_id(self, label: str):
        try:
            with self.__pool.connection() as conn:
                result = None
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL("SELECT label FROM {} where id = %s")
                        .format(sql.Identifier('datasource_view')),
                        [label])
                    res = cur.fetchone()
                    if res is None:
                        return None
                    for record in res:
                        result = record
        except Exception as e:
            logger.error(f"Error while reading data source configuration for {id}: {str(e)}")
            raise ConfigurationError(f"Error while reading data source configuration for {id}")
        return result

    def get_id_from_label(self, label: str):
        try:
            with self.__pool.connection() as conn:
                result = None
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL("SELECT id FROM {} where label = %s")
                        .format(sql.Identifier('datasource_view')),
                        [label])
                    res = cur.fetchone()
                    if res is None:
                        return None
                    for record in res:
                        result = record
        except Exception as e:
            logger.error(f"Error while reading data source configuration for {id}: {str(e)}")
            raise ConfigurationError(f"Error while reading data source configuration for {id}")
        return result

    def get_slaves(self, datasource):
        try:
            with self.__pool.connection() as conn:
                result = list()
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL("SELECT datasource FROM {} where metadatasource = %s")
                        .format(sql.Identifier('metadatasource_reference')),
                        [datasource])
                    res = cur.fetchall()
                    if res is None:
                        return None
                    for record in res:
                        result.append(record[0])
        except Exception as e:
            logger.error(f"Error while reading data source configuration for {id}: {str(e)}")
            raise ConfigurationError(f"Error while reading data source configuration for {id}")
        return result

    def get_master(self, datasource):
        try:
            with self.__pool.connection() as conn:
                result = None
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL("SELECT metadatasource FROM {} where datasource = %s")
                        .format(sql.Identifier('metadatasource_reference')),
                        [datasource])
                    res = cur.fetchall()
                    if res is None:
                        return None
                    for record in res:
                        result = record[0]
        except Exception as e:
            logger.error(f"Error while reading data source configuration for {id}: {str(e)}")
            raise ConfigurationError(f"Error while reading data source configuration for {id}")
        return result

    def __retrieve_datasource_configuration(self, id: str) -> dict | None:
        """
        Read the configuration json of a datasource from the database
        :param id: The is of the datasource
        :return: A dictionary containing the datasource configuration parameters. None if the id is not registered
        """
        try:
            with self.__pool.connection() as conn:
                result = None
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL("SELECT configuration, has_QL FROM {} where id = %s")
                        .format(sql.Identifier('datasource_view')),
                        [id])
                    res = cur.fetchall()
                    if res is None:
                        return None
                    for record in res:
                        result = record
                        if result[0]["hostname"][-1] == "/":
                            result[0]["hostname"] = result[0]["hostname"][0:-1]
                        result[0]['has_QL'] = result[1]
                        result = result[0]
            """
                               res = cur.fetchall()
                    if res is None:
                        return None
                    for record in res:
                        result = record
                    print(result)
                    session = Session(id=result[0],
                                      user_id=result[1],
                                      error_code=result[3],
                                      error=result[2],
                                      session_id=result[4])
            """
        except Exception as e:
            logger.error(f"Error while reading data source configuration for {id}: {str(e)}")
            raise ConfigurationError(f"Error while reading data source configuration for {id}")
        return result

    def save_session(self, session: Session, start_position: int):
        try:
            with self.__pool.connection() as conn:
                if self.__check_session(session.user_id, session.session_id, conn) != 0:
                    self.__delete_session(session.user_id, session.session_id, conn)
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL("INSERT INTO {} (user_id, error, error_code, session_id, request) values (%s, %s, %s, %s, %s)  RETURNING id")
                        .format(sql.Identifier('session')),
                        [session.user_id, session.error, session.error_code, session.session_id, json.dumps(session.request)])
                    session.id = cur.fetchone()[0]
                    logger.debug(f"SESSION ID: {session.id}")
                    for pos, response in enumerate(session.responses):
                        self.__save_response(response, session, pos, conn, start_position=start_position)
                conn.commit()
        except Exception as e:
            logger.error(f"Error while saving session for user_id: {session.user_id} and session: {session.session_id} : {type(e)}: {str(e)}")
            raise ConfigurationError(f"Error while saving session for user_id: {session.user_id} and session: {session.session_id}")

    def load_session(self, user_id: str, session_id: str, datasource: str, top: int = 0, skip: int = 0):
        try:
            with self.__pool.connection() as conn:
                result = None
                session: Session | None = None
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL("SELECT id, user_id, error, error_code, session_id, request FROM {} where user_id = %s and session_id = %s")
                        .format(sql.Identifier('session')),
                        [user_id, session_id])
                    res = cur.fetchall()
                    if res is None:
                        return None
                    for record in res:
                        result = record
                    print(result)
                    session = Session(id=result[0],
                                      user_id=result[1],
                                      error_code=result[3],
                                      error=result[2],
                                      session_id=result[4],
                                      request=result[5])
                    session.responses = self.__load_responses(session, conn, datasource, top, skip)
                    self.__unify_slaves_results(session.responses)
                    # logger.debug(f"SESSION: {type(session.responses[0])}")
                    # logger.debug(f"SESSION: {session.responses[0]}")
        except Exception as e:
            logger.error(f"Error while loading session for user_id: {user_id} and session: {session_id} : {str(e)}")
            raise ConfigurationError(f"Error while loading session for user_id: {user_id} and session: {session_id}")
        return session

    def add_quantum(self):
        pass

    def check_quantum(self, user_id: str, session_id: str, datasource: str, skip: int = 0, top: int = 0) -> Tuple[int, List[int]]:
        try:
            with self.__pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL("""SELECT r.id, ri.position
FROM {} AS ri
JOIN {} AS r
  ON ri.response = r.id
JOIN {} AS s
  ON r.session = s.id
WHERE r.datasource = %s
  AND s.session_id = %s
  AND s.user_id = %s;
""").format(sql.Identifier('response_item'), sql.Identifier('response'), sql.Identifier('session')),
                        [datasource, session_id, user_id])
                    res = cur.fetchall()
                    # logger.debug(res)
                    if res is None or len(res) == 0:
                        return None, None

                    response_id = res[0][0]
                    covered_positions = [x[1] for x in res]
                    # logger.debug(f'Response id : {response_id}')
                    # logger.debug(f'Covered positions: {covered_positions}')
                    quantum_handler = QuantumHandler(self.get_cache_quantum_size())
                    first_quantum_head, _ = quantum_handler.get_quantum_borders(quantum_handler.calculate_quantum(skip))
                    last_quantum_head, _ = quantum_handler.get_quantum_borders(quantum_handler.calculate_quantum(skip + top - 1))
                    range_heads = [*range(first_quantum_head, last_quantum_head + 1, self.get_cache_quantum_size())]
                    # logger.debug(f'First quantum head {first_quantum_head}')
                    # logger.debug(f'Last quantum head {last_quantum_head}')
                    # logger.debug(f'Heads : {range_heads}')

                    missing_positions = [x for x in range_heads if x not in covered_positions]

                    return response_id, missing_positions
        except Exception as e:
            logger.error(f"Error while checking quantum for user_id: {user_id} and session: {session_id} : {str(e)}")
#             query_string = psycopg.ClientCursor(conn).mogrify(sql.SQL("""SELECT r.id
# FROM {} AS ri
# JOIN {} AS r
#   ON ri.response = r.id
# JOIN {} AS s
#   ON r.session = s.id
# WHERE ri.position = %s
#   AND r.datasource = %s
#   AND s.session_id = %s
#   AND s.user_id = %s;
# """).format(sql.Identifier('response_item'), sql.Identifier('response'), sql.Identifier('session')),
#                         [skip+1, datasource, session_id, user_id])
#             logger.error(query_string)
            raise ConfigurationError(f"Error while checking quantum for user_id: {user_id} and session: {session_id}")

    def __unify_slaves_results(self, expanded_result: List[Response] | None):
        indices_to_remove = set()
        slave_datasources_results = dict()
        for index, response in enumerate(expanded_result):
            metadatasource = self.get_master(response.datasource)
            if metadatasource is not None:
                if metadatasource not in slave_datasources_results:
                    slave_datasources_results[metadatasource] = list()
                slave_datasources_results[metadatasource].append(response)
                indices_to_remove.add(index)
        # Rimozione risposte da sostituire
        to_return = [obj for i, obj in enumerate(expanded_result) if i not in indices_to_remove]

        logger.debug(f"???????????????????????????????? {slave_datasources_results}")

        return expanded_result

    def update_response(self, response: dict, datasource: str, response_id: int, start_position: int, quicklooks: list = None):
        try:
            with self.__pool.connection() as connection:
                if response is not None:
                    if 'value' in response:
                        response_items = response['value']
                        response['value'] = []  # Odata
                    else:
                        response_items = response['features']
                        response['features'] = []  # Stac
                packet_id_to_response_item_id = dict()
                for item in response_items:
                    item_id = self.__save_response_item(item, response_id, start_position, connection)
                    if 'Id' in item:
                        packet_id_to_response_item_id[item['Id']] = item_id
                    else:
                        packet_id_to_response_item_id[item['id']] = item_id
                    start_position += 1
                # for qv in quicklooks:
                #     self.__save_quicklook(qv, packet_id_to_response_item_id[qv.packet_id], connection)
        except Exception as e:
            logger.error(f"Error updating response: {response_id}: {type(e)}: {str(e)}")
            raise ConfigurationError(f"Error updating response: {response_id}")

    def __save_response(self, response: Response, session: Session, position: int, connection, start_position: int = 0):
        if type(response.total) is not int:  # Some datasources answer with a string instead a null value
            response.total = None
        with connection.cursor() as cur:
            if response.json_response is not None:
                if 'value' in response.json_response:
                    response_items = response.json_response['value']
                    response.json_response['value'] = []  # Odata
                else:
                    response_items = response.json_response['features']
                    response.json_response['features'] = []  # Stac
            cur.execute(
                sql.SQL(
                    "INSERT INTO {} (datasource, json_response, error, error_code, total, session, position) values (%s, %s, %s, %s, %s, %s, %s)  RETURNING id")
                .format(sql.Identifier('response')),
                [response.datasource,
                 json.dumps(response.json_response),
                 response.error,
                 response.error_code,
                 response.total,
                 session.id,
                 position])
            if response.json_response is not None:
                response.id = cur.fetchone()[0]
                packet_id_to_response_item_id = dict()
                pos = start_position
                for item in response_items:
                    item_id = self.__save_response_item(item, response.id, pos, connection)
                    if 'Id' in item:
                        packet_id_to_response_item_id[item['Id']] = item_id
                    else:
                        packet_id_to_response_item_id[item['id']] = item_id
                    pos += 1
                # for qv in response.quicklooks:
                #     self.__save_quicklook(qv, packet_id_to_response_item_id[qv.packet_id], connection)

    def __load_responses(self, session: Session, connection, datasource: str, top: int, skip: int = 0):
        try:
            responses = list()
            with connection.cursor() as cur:
                if datasource is None:
                    cur.execute(
                        sql.SQL(
                            "SELECT id, datasource, json_response, error, error_code, total FROM {} where session = %s")
                        .format(sql.Identifier('response')),
                        [session.id])
                else:
                    cur.execute(
                        sql.SQL(
                            "SELECT id, datasource, json_response, error, error_code, total FROM {} where session = %s and datasource = %s")
                        .format(sql.Identifier('response')),
                        [session.id, datasource])
                res = cur.fetchall()
                if res is None:
                    return None
                for record in res:
                    response = Response(id=record[0],
                                        datasource=record[1],
                                        responses=record[2],
                                        error=record[3],
                                        error_code=record[4],
                                        total=record[5]
                                        )
                    response_items = self.__load_response_items(response, connection, top=top, skip=skip)
                    response.quicklooks = self.__load_quicklooks(response_items, connection)
                    for item in response_items:
                        if 'value' in response.json_response:
                            response.json_response['value'].append(item.body)  # OData
                        else:
                            response.json_response['features'].append(item.body)
                            if 'context' in response.json_response:
                                response.json_response['context']['returned'] = len(response_items)  # Eup catalogue
                            else:
                                response.json_response['numReturned'] = len(response_items)  # Mission planning
                    responses.append(response)
        except Exception as e:
            logger.error(f"Error while loading response for session: {session.session_id}: {type(e)}: {str(e)}")
            raise ConfigurationError(f"Error while loading response for session: {session.session_id}")
        return responses

    def __save_response_item(self, item: dict, response_id: int, position: int, connection):
        item_id = -1
        with connection.cursor() as cur:
            cur.execute(
                sql.SQL(
                    "INSERT INTO {} (body, response, position) values (%s, %s, %s) returning id")
                .format(sql.Identifier('response_item')),
                [json.dumps(item),
                 response_id,
                 position
                 ])
            item_id = cur.fetchone()[0]
        return item_id

    """
    WITH starting_point AS (
    SELECT id
    FROM response_item
    WHERE position = %s and response = %s
)
SELECT position
FROM response_item
WHERE id >= (SELECT id FROM starting_point) and response = %s
ORDER BY position
LIMIT %s;"""

    def __load_response_items(self, response: Response, connection, top: int, skip: int = 0):
        logger.debug(f'Reading items from cache with borders: skip: {skip}, top: {top}')
        try:
            items = list()
            with connection.cursor() as cur:
                cur.execute(
                    sql.SQL("""
SELECT id, body
FROM response_item
WHERE position >= %s and response = %s
ORDER BY position
LIMIT %s;""").format(sql.Identifier('response_item')),
                    [skip, response.id, top])
                res = cur.fetchall()

                if res is None:
                    return None
                for record in res:
                    item = ResponseItem(id=record[0],
                                        body=record[1]
                                        )
                    items.append(item)
        except Exception as e:
            logger.error(f"Error while loading response items for response: {response.id}: {str(e)}")
            raise ConfigurationError(f"Error while loading response items for response: {response.id}")
        return items

    def __load_quicklooks(self, response_items: List[ResponseItem], connection):
        try:
            quick_looks = list()
            if len(response_items) != 0:
                response_item_ids = list()
                for item in response_items:
                    response_item_ids.append(item.id)
                with connection.cursor() as cur:
                    cur.execute(
                        sql.SQL(
                            "SELECT id, packet_id, image FROM {} where response_item = ANY(%s)")
                        .format(sql.Identifier('quick_look')),
                        [response_item_ids])
                    res = cur.fetchall()
                    if res is None:
                        return None
                    for record in res:
                        image = None
                        if record[2] is not None:
                            image = record[2]
                        ql = QuickLook(
                            unique_id=record[0],
                            packet_id=record[1],
                            image_b64=image
                        )
                        quick_looks.append(ql)
        except Exception as e:
            logger.error(f"Error while loading quicklooks: {str(e)}")
            raise ConfigurationError(f"Error while loading quicklooks")
        return quick_looks

    def __save_quicklook(self, quicklook: QuickLook, response_item_id: int, connection):
        with connection.cursor() as cur:
            cur.execute(
                sql.SQL(
                    "INSERT INTO {} (packet_id, image, response_item) values (%s, %s, %s)  RETURNING id")
                .format(sql.Identifier('quick_look')),
                [quicklook.packet_id,
                 quicklook.image_b64,
                 response_item_id
                 ])
            quicklook.unique_id = cur.fetchone()[0]

    def __check_session(self, user_id: str, session_id: str, connection):
        count = 0
        try:
            with connection.cursor() as cur:
                cur.execute(
                    sql.SQL(
                        "SELECT count(*) FROM {} where user_id = %s and session_id = %s")
                    .format(sql.Identifier('session')),
                    [user_id, session_id])
                result = cur.fetchone()
                count = result[0]
        except Exception as e:
            logger.error(f"Error while checking session existence: {str(e)}")
            raise ConfigurationError(f"Error while checking session existence")
        return count

    def __delete_session(self, user_id: str, session_id: str, connection):
        try:
            with connection.cursor() as cur:
                cur.execute(
                    sql.SQL(
                        "DELETE FROM {} WHERE user_id = %s and session_id = %s")
                    .format(sql.Identifier('session')),
                    [user_id, session_id])
        except Exception as e:
            logger.error(f"Error while deleting session: {str(e)}")
            raise ConfigurationError(f"Error while deleting session")

    def read_aoi(self, aoi_name: str = None) -> List[AOI]:
        try:
            with self.__pool.connection() as conn:
                results: List[AOI] = list()
                with conn.cursor() as cur:
                    if aoi_name is None:
                        cur.execute(
                            sql.SQL("SELECT name, coordinates FROM {}")
                            .format(sql.Identifier('aoi')),
                            [])
                    else:
                        cur.execute(
                            sql.SQL("SELECT name, coordinates FROM {} where name = %s")
                            .format(sql.Identifier('aoi')),
                            [aoi_name])
                    res = cur.fetchall()
                    if res is None:
                        return None
                    for record in res:
                        results.append(AOI(record[0], record[1]))
        except Exception as e:
            logger.error(f"Error while reading AOI. {type(e)}: {str(e)}")
            raise ConfigurationError(f"Error while reading AOI.")
        return results

    def add_postponed_process(self,
                              datasource: str,
                              datastrip_id: str,
                              date_start: str,
                              date_end: str,
                              aoi: list[list[list[float]]],
                              aoi_name: str,
                              process_id: str,
                              force_execution: bool = True):
        try:
            with self.__pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL("SELECT count(*) from {} where process_id = %s")
                        .format(sql.Identifier('aoi_postponed_processes')),
                        [process_id])
                    result = cur.fetchone()
                    count = result[0]
                    logger.debug(f"**************************************** Trovati {count} risultati per {process_id}")
            if count != 1:
                with self.__pool.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            sql.SQL("INSERT INTO {} (datasource, datastrip_id, date_start, date_end, aoi, aoi_name, process_id, force_execution) values (%s, %s, %s, %s, %s, %s, %s, %s)")
                            .format(sql.Identifier('aoi_postponed_processes')),
                            [datasource, datastrip_id, date_start, date_end, json.dumps(aoi), aoi_name, process_id, force_execution])
                    conn.commit()
            else:
                logger.debug("****************************************** Incremento attempts!")
                self.increment_attempts(process_id)
        except Exception as e:
            logger.error(f"Error while saving postponed aup process. {type(e)}: {str(e)}")
            raise ConfigurationError(f"Error while saving postponed aup process.")

    def read_postponed_processes(self) -> List[PostponedProcess]:
        try:
            with self.__pool.connection() as conn:
                results = list()
                with conn.cursor() as cur:

                    cur.execute(
                        sql.SQL("SELECT id, datastrip_id, datasource, date_start, date_end, aoi, attempts, aoi_name, process_id, force_execution from {}")
                        .format(sql.Identifier('aoi_postponed_processes')),
                        [])
                    res = cur.fetchall()
                    if res is None:
                        return None
                    for record in res:
                        results.append(PostponedProcess(id=record[0],
                                                        datastrip_id=record[1],
                                                        datasource=record[2],
                                                        start_date=record[3],
                                                        end_date=record[4],
                                                        aoi=record[5],
                                                        attempts=record[6],
                                                        aoi_name=record[7],
                                                        process_id=record[8],
                                                        force_execution=record[9]
                                                        ))
        except Exception as e:
            logger.error(f"Error while reading postponed processes. {type(e)}: {str(e)}")
            raise ConfigurationError(f"Error while reading postponed processes.")
        return results

    def increment_attempts(self, _id):
        try:
            with self.__pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL("update {} set attempts = attempts + 1 where process_id = %s")
                        .format(sql.Identifier('aoi_postponed_processes')),
                        [_id])
                conn.commit()
        except Exception as e:
            logger.error(f"Error while incrementing attempts for aoi process. {type(e)}: {str(e)}")
            raise ConfigurationError(f"Error while incrementing attempts for aoi process.")

    def delete_postponed_process(self, _id):
        try:
            with self.__pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL("delete from {} where process_id = %s")
                        .format(sql.Identifier('aoi_postponed_processes')),
                        [_id])
                conn.commit()
        except Exception as e:
            logger.error(f"Error while deleting postponed aoi process. {type(e)}: {str(e)}")
            raise ConfigurationError(f"Error while deleting postponed aoi process.")

    def log_aoi(self,
                process_id: str,
                status_code: int,
                status_message: str,
                datasource: str = None,
                aoi: list[list[list[float]]] = None,
                aoi_name: str = None,
                datastrip_id: str = None,
                date_start: str = None,
                date_end: str = None,
                eup_packet_id: str = None
                ):
        try:
            with self.__pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL("INSERT INTO {} (process, datasource, datastrip_id, date_start, date_end, aoi, aoi_name, status_code, status_message, eup_packet_id) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)")
                        .format(sql.Identifier('aoi_processes_log')),
                        [process_id, datasource, datastrip_id, date_start, date_end, json.dumps(aoi), aoi_name, status_code, status_message, eup_packet_id])
                conn.commit()
        except Exception as e:
            logger.error(f"Error writing aup process log. {type(e)}: {str(e)}")
            raise ConfigurationError(f"Error writing aup process log.")

    def get_access_token(self, session_id: str, auth_server: str) -> Tuple[str, int] | Tuple[None, None]:
        try:
            with self.__pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL("SELECT access_token, access_token_expiration FROM {} where session_id = %s and auth_server = %s")
                        .format(sql.Identifier('download_sessions')),
                        [session_id, auth_server])
                    res = cur.fetchall()
                    if cur.rowcount == 0:
                        return None, None
                    logger.debug(res)
                    for record in res:
                        access_token = record[0]
                        expiration = record[1]
        except Exception as e:
            logger.error(f"Error while reading data source configuration for {id}: {str(e)}")
            raise ConfigurationError(f"Error while reading data source configuration for {id}")
        return access_token, expiration

    def refresh_download_tokens(self,
                                session_id: str,
                                auth_server: str,
                                access_token: str,
                                access_token_expiration: float,
                                refresh_token: str,
                                refresh_token_expiration: float):
        """
        Update the cached authentication data for a specific authentication service
        :param session_id:
        :param auth_server: The is of the authentication service
        :param access_token: The access token
        :param access_token_expiration: The expiration date of the access token
        :param refresh_token: The refresh token
        :param refresh_token_expiration: The expiration date of the refresh token
        :return:
        """
        try:
            with self.__pool.connection() as conn:
                refresh_token_value = f"'{refresh_token}'" if refresh_token is not None else "null"
                refresh_token_expiration_value = f"{int(refresh_token_expiration)}" if refresh_token_expiration is not None else None
                with conn.cursor() as cur:
                    query = sql.SQL("""insert into {}(access_token, refresh_token, access_token_expiration, refresh_token_expiration, session_id, auth_server) values(%s, %s, %s, %s, %s, %s) 
                        ON CONFLICT (session_id, auth_server) DO 
                        UPDATE set access_token = %s, refresh_token = %s, access_token_expiration=%s, refresh_token_expiration=%s;""").format(sql.Identifier('download_sessions'))
                    cur.execute(
                        query,
                        [access_token, refresh_token_value, int(access_token_expiration), refresh_token_expiration_value, session_id, auth_server,
                         access_token, refresh_token_value, int(access_token_expiration), refresh_token_expiration_value])

                    conn.commit()
        except Exception as e:
            logger.error(f"Error while refreshing download tokens for {auth_server}: {str(e)}")
            raise ConfigurationError(f"Error while refreshing download tokens for {auth_server}")

    def get_s3_bucket(self) -> str:
        configs = Properties()
        with open('copsi_be.config', 'rb') as config_file:
            configs.load(config_file)
        return configs.get("s3_bucket").data

    def get_aoi_datasource(self) -> str:
        configs = Properties()
        with open('copsi_be.config', 'rb') as config_file:
            configs.load(config_file)
        return configs.get("aoi_datasource").data

    def get_cache_quantum_size(self) -> int:
        configs = Properties()
        with open('copsi_be.config', 'rb') as config_file:
            configs.load(config_file)
        return int(configs.get("quantum_size").data)

    def is_eup_production_enalbled(self) -> str:
        configs = Properties()
        with open('copsi_be.config', 'rb') as config_file:
            configs.load(config_file)
        return configs.get("enable_eup_production").data

