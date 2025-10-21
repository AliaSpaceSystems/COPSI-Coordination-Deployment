import urllib.parse
import concurrent
import copy
import json
import os
import re
import sys
import time
from abc import ABC, abstractmethod
import datetime
from threading import Thread
import logging
import traceback
from concurrent.futures import as_completed
from typing import List
from urllib.parse import urlparse

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from pygeofilter.backends.cql2_json import to_cql2
from pygeofilter.parsers.cql2_text import parse

import requests
from psycopg2.pool import PoolError

import CopsiConfiguration
from CopsiAuthentication import IdentificationServerConnector, \
    AuthenticationError,MockIdentificationServerConnector,S2BIdentificationServerConnector, \
    S2CIdentificationServerConnector, \
    S3AIdentificationServerConnector,S3BIdentificationServerConnector,S1AIdentificationServerConnector, \
    S5PIdentificationServerConnector,S2AIdentificationServerConnector,CDSEIdentificationServerConnector, \
    ACRIIdentificationServerConnector,WERUMIdentificationServerConnector, \
    SimpleLTAS5PIdentificationServerConnector, \
    EXPRIVIAS1IdentificationServerConnector,EXPRIVIAS2IdentificationServerConnector, \
    EXPRIVIAS3IdentificationServerConnector,CloudferroIdentificationServerConnector, \
    DummyIdentificationServerConnector,S1CWERUMREFIdentificationServerConnector, \
    S1CWERUMOPEIdentificationServerConnector,S1CSercoIdentificationServerConnector,S3BTPZIdentificationServerConnector, \
    AuxipIdentificationServerConnector,ReproIdentificationServerConnector,S1DIdentificationServerConnector, \
    GSSIdentificationServerConnector
from CopsiAuthentication import AuthServiceNotKnownError
from CopsiConfiguration import DataSourceNotKnownError
# from fastapi.logger import logger


logger = logging.getLogger("copsi_be")

S3_BUCKET = CopsiConfiguration.ConfigurationHandler().get_s3_bucket()


class InvalidNameSearchPattern(Exception):
    pass


class UnknownMissionError(Exception):
    pass


class StorageError(Exception):
    pass


class DatasourceHasNoDownloadableProductsException(Exception):
    pass


class ClientTimeoutException(Exception):
    pass


class DataSourceError(Exception):
    pass


class ProductNotFoundError(Exception):
    pass


class DatasourceAuthenticationError(Exception):
    pass


class UnknownParameterType(Exception):
    pass


class DateOutOfRangeException(Exception):
    pass


class ServerError(Exception):
    pass


def check_consecutive_strings(string_list, input_string):
    # Build a regex pattern for all consecutive pairs
    consecutive_patterns = [re.escape(string_list[i]) + re.escape(string_list[j])
                            for i in range(len(string_list)) for j in range(len(string_list)) if i != j]
    combined_pattern = "|".join(consecutive_patterns)  # Combine into a single regex

    # Search for any of the patterns
    match = re.search(combined_pattern, input_string)
    if match:
        raise DataSourceError(f"Consecutive operators found: '{match.group(0)}' in the input string.")


def add_implicit_ands(input_string):
    tokens = ['or', 'and']
    words = re.split(r'(\s+)', input_string)  # Split text into words and spaces (preserve spaces)

    result = []
    for i, part in enumerate(words):
        if part.isspace():
            prev_word = words[i - 1] if i > 0 else ""
            next_word = words[i + 1] if i < len(words) - 1 else ""
            if prev_word not in tokens and next_word not in tokens:
                result.append(" and ")
            else:
                result.append(part)
        else:
            result.append(part)

    return ''.join(result)


def convert_single_pattern_to_odata(p):
    if not p:
        return ""
    if "*" not in p:
        return f"contains(Name, '{p}')"
    if p.startswith("*") and p.endswith("*"):
        return f"contains(Name, '{p[1:-1]}')"
    elif p.startswith("*"):
        return f"endswith(Name, '{p[1:]}')"
    elif p.endswith("*"):
        return f"startswith(Name, '{p[:-1]}')"
    else:
        return f"Name eq '{p}'"


def convert_single_pattern_to_stac(p):
    if not p:
        return ""
    if "*" not in p:
        return f"id like '%{p}%'"
    if p.startswith("*") and p.endswith("*"):
        return f"id like '%{p[1:-1]}%'"
    elif p.startswith("*"):
        return f"id like '%{p[1:]}'"
    elif p.endswith("*"):
        return f"id like '{p[:-1]}%'"
    else:
        return f"id eq '{p}'"

def logical_operators_to_lower(query: str):
    query = query.replace(' AND ', ' and ')
    query = query.replace(' OR ', ' or ')
    return str(query)

def pattern_to_query(pattern: str, converter) -> str:
    pattern = logical_operators_to_lower(pattern)
    logger.debug(f'Start pattern: {pattern}')
    pattern = re.sub(r'\s+', ' ', pattern).strip()
    check_consecutive_strings(['and', 'or'], pattern)
    pattern = add_implicit_ands(pattern)
    words = pattern.split(' ')
    for i in range(len(words) - 1):
        if words[i] in ["and", "or"] and (words[i + 1] in ["and", "or"] or words[i - 1] in ["and", "or"]):
            raise InvalidNameSearchPattern("The words 'and' and 'or' cannot appear near each other.")


    logger.debug(f'End pattern: {pattern}')
    tokenized = re.split(r'(\band\b|\bor\b|[()])', pattern)
    odata_parts = []

    for token in tokenized:
        token = token.strip()
        if not token:
            continue
        if token.lower() in ("and", "or", "(", ")"):
            odata_parts.append(token.lower())
        else:

            odata_parts.append(converter(token))
    return " ".join(odata_parts)


def is_iso_date(value):
    """
    Check if the given string contains a date in ISO 8601 format.

    ISO 8601 date patterns:
    - YYYY-MM-DD
    - YYYY-MM-DDTHH:MM:SS
    - Variations with time zone, milliseconds

    Returns True if a valid ISO date is found, otherwise False.
    """

    # Regular expression for ISO 8601 date
    iso_date_pattern = (
        r'\d{4}-'  # Year: exactly 4 digits
        r'(0[1-9]|1[0-2])-'  # Month: 01-12
        r'(0[1-9]|[12][0-9]|3[01])'  # Day: 01-31
        r'(?:T'  # Optional 'T' separator for date-time
        r'([01]\d|2[0-3]):'  # Hour: 00-23
        r'([0-5]\d):'  # Minute: 00-59
        r'([0-5]\d)'  # Second: 00-59
        r'(?:\.\d+)?'  # Optional fractional seconds
        r'(?:Z|[+-](?:[01]\d|2[0-3]):?[0-5]\d)?)?'  # Optional time zone (Z or ±HH:MM)
    )

    # Search for the ISO 8601 date in the string
    match = re.search(iso_date_pattern, value)

    return match is not None  # Return True if a match is found


def tags_to_dict(tags: list[dict]):
    return {tag['name']: tag['value'] for tag in tags}


def modifyDateSearchValues(data):
    # If the current data is a dictionary, we recurse into its values
    if isinstance(data, dict):
        for key, value in data.items():
            data[key] = modifyDateSearchValues(value)

    # If the current data is a list, we iterate over the items
    elif isinstance(data, list):
        for i, item in enumerate(data):
            data[i] = modifyDateSearchValues(item)

    # If the current data is a string, we apply the pattern matching and modification
    elif isinstance(data, str):
        if is_iso_date(data):
            return {'timestamp': data}

    # Return the data as is if it's not a string, list, or dict
    return data


class S3Storage:

    def __init__(self):
        self.__bucket_name = S3_BUCKET
        self.__endpoint = "https://s3.gra.io.cloud.ovh.net/"

    def get_index_from_href(self, path):
        fixed_part = f"{self.__bucket_name}/"
        position = path.rfind(fixed_part)
        if position != -1:
            return path[position + len(fixed_part):]
        return path

    def __get_client(self):
        session = boto3.Session(
            aws_access_key_id="849938e148804360b4a6e689e365d941",
            aws_secret_access_key="c61e284bf5d5443bbda116f80e62ce32",
            region_name="gra",
        )
        s3 = session.client(
            "s3", endpoint_url=self.__endpoint)
        return s3

    def load_to_file(self, href: str, target_file: str) -> bool:
        s3 = self.__get_client()
        key = self.__get_index_from_href(href)
        logger.debug(f"Download del prodotto con key: {key}")
        try:
            response = s3.get_object(Bucket=self.__bucket_name, Key=key)
        except Exception as ex:
            if str(type(ex)) == "<class 'botocore.errorfactory.NoSuchKey'>":
                return False
            else:
                raise StorageError(ex)
        if response['ResponseMetadata']['HTTPStatusCode'] != 200:
            print(f"Error during download: http cose = {response['ResponseMetadata']['HTTPStatusCode']}")
            raise StorageError(f"Error during download: http cose = {response['ResponseMetadata']['HTTPStatusCode']}")
        with open(target_file, 'wb') as myfile:
            for line in response['Body']:
                myfile.write(line)
        return True

    def save_product(self, document: str, file_name: str = None) -> str:
        s3 = self.__get_client()
        if file_name is None:
            file_path_components = document.split('/')
            file_name_and_extension = file_path_components[-1].rsplit('.', 1)
            file_name = '.'.join(file_name_and_extension)
        key = os.path.join("products", file_name)
        try:
            s3.upload_file(document, self.__bucket_name, key)
        except Exception as ex:
            print(f"Error during upload: {type(ex)}: {str(ex)}")
            raise StorageError(f"Error during upload: {type(ex)}: {str(ex)}")
        return key

    def load_product(self, key: str):
        try:
            logger.debug("Prelevamento client")
            s3_client = self.__get_client()
            logger.debug("Inizio download")
            response = s3_client.get_object(Bucket=self.__bucket_name, Key=key)
            logger.debug(response)
            stream = response['Body'].iter_chunks(1024)
            for chunk in stream:
                yield chunk
            stream.close()
        except BotoCoreError as s3_err:
            logger.error(f"Errore durante il download da S3: {s3_err}")
            raise StorageError(s3_err)
        except ClientError as s3_err:
            if s3_err.response['Error']['Code'] == 'NoSuchKey':
                logger.debug(f"File not found in catalog")
            raise ProductNotFoundError()
        except Exception as s3_err:
            logger.error(f"Errore generico durante il download da S3: {s3_err}")
            raise StorageError(s3_err)


class PageSizeConversion:
    """
    Converts the skip - size pagination system to page - page size one
    """

    def __init__(self, offset, limit):
        self.pageSize = None
        self.page = None
        self.headWaste = None
        self.tailWaste = None
        self.calculate(offset, limit)

    def calculate(self, offset, limit):
        for window in range(limit, offset + limit + 1):
            for leftShift in range(0, window - limit + 1):
                if (offset - leftShift) % window == 0:
                    self.pageSize = window
                    self.page = (offset - leftShift) // self.pageSize

                    self.headWaste = leftShift
                    self.tailWaste = ((self.page + 1) * self.pageSize) - (offset + limit)
                    return


class Mission:
    def __init__(self, name: str, queryString: str):
        self.name = name
        self.queryString = queryString


def flatten_thread_list(matrix):
    return [item for row in matrix for item in row]


def populate_error_response(responses_array: List[dict], data_source: str, error: str, error_code: int) -> List[dict]:
    """
    Creates an error response
    :param responses_array: The datasource response to populate
    :param data_source: The name of the datasource
    :param error: Error message
    :param error_code: Error code
    :return: The response populated with the error
    """
    thread_response = dict()
    thread_response['datasource'] = data_source
    thread_response['total'] = 0
    thread_response['response'] = None
    thread_response['error'] = error
    thread_response['error_code'] = error_code
    responses_array.append(thread_response)


def extract_qv_thread(d: dict):
    """
    Extract the quick look threads from the response dictionary
    :param d:
    :return:
    """
    threads = []
    for value in d.values():
        if isinstance(value, dict):
            threads.extend(extract_qv_thread(value))
        else:
            threads.append(value)
    return threads


def count_results(response: dict) -> int:
    """
    This function count the number of results returned by a datasource.
    It works for odata responses and stac responses as well.
    :param response: The response of the datasource
    :return: The number of returned responses
    """
    if response is None:
        return 0

    if 'value' in response:  # Odata
        return len(response['value'])
    elif 'context' in response:  # New EUP Catalog
        if 'matched' in response['context']:
            return response['context']['matched']
        else:
            return len(response['features'])
    elif 'numberMatched' in response:
        return response['numberMatched']  # OLD EUP Catalog
    else:
        return response['numMatched']  # Mission planning


def search_for_products(filter_params: dict, with_ql: bool = True, dummy: bool = False) -> dict:
    """
    Main search function. It calls the requested datasources with the filter parameters and process the responses.
    It includes the QLs retrieve and put the single answers together.
    :param filter_params: Dictionary containing the filter parameters
    :param with_ql: boolean to activate/deactivate the QLs retrieving
    :return: A dictionary containing the response json
    """
    datasources = filter_params['datasources']

    response = dict()
    response['responses'] = list()

    response['error'] = None
    search_threads = dict()
    # Cycle through datasources
    for datasource in datasources:
        # Retrieve datasource id the label provided from the request
        datasource_id = CopsiConfiguration.ConfigurationHandler().get_id_from_label(label=datasource)
        # Retrieve the datasource configuration
        datasource_configuration = CopsiConfiguration.ConfigurationHandler().get_metadatasource_configuration(
            datasource=datasource_id)
        # If there is no configuration it means the datasource is not known
        if datasource_configuration is None:
            populate_error_response(response['responses'], datasource, f"Data Source not known: {datasource}", 1)
            continue
        # Sometimes a label is related to a "meta datasource", a group of datasources, and it is considere a master datasource.
        is_a_master = datasource_configuration[0]
        if is_a_master:
            # Retrieve the slaves datasources
            slaves = CopsiConfiguration.ConfigurationHandler().get_slaves(datasource=datasource_id)
            # Retrieve the slaves labels
            slaves = [CopsiConfiguration.ConfigurationHandler().get_label_from_id(label=x) for x in slaves]
            # Add the slaves to the list of datasource to use and continue the cycle
            datasources.extend(slaves)
            continue
        try:
            # Creation of the info retriever object related to the datasource
            retriever = DataSourceConnectorAbstractFactory.getSourceConnectorFactory(
                datasource).getProductInfoRetriever()
            retriever.dummy = dummy
        except DataSourceNotKnownError:
            populate_error_response(response['responses'], datasource, f"Data Source not known: {datasource}", 1)
            continue
        except DataSourceError:
            populate_error_response(response['responses'], datasource, f"Data Source not known: {datasource}", 2)
            continue
        except AuthServiceNotKnownError as error:
            populate_error_response(response['responses'], datasource, f"Authentication service not known: {error}", 3)
            continue
        except CopsiConfiguration.ConfigurationError as error:
            populate_error_response(response['responses'], datasource, f"{error}", 4)
            continue
        try:
            # Add the filter params to the retriever
            retriever.configure(filter_params)
        except DateOutOfRangeException as error:
            logger.debug("DATE OUT OF RANGE")
            populate_error_response(response['responses'], datasource, f"Date range", 5)
            continue
        # Add the retriever to the list of retrievers to use
        search_threads[datasource] = [retriever]

    logger.debug("Avvio Thread di ricerca")
    # Start the retrievers in different threads and wait for the responses
    with concurrent.futures.ThreadPoolExecutor() as executor:
        futures = list()
        for thread in flatten_thread_list([i for i in search_threads.values()]):
            executor.submit(thread.run)
            time.sleep(0.5)

        for _ in as_completed(futures):
            time.sleep(0.1)
            pass

    logger.debug("Thread di ricerca terminati")

    logger.debug("Inizio lettura risultati")

    # Ciclo di popolamento della risposta
    for k, v in search_threads.items():
        thread_response = dict()
        thread_response['datasource'] = k
        search_result = v[0]
        # In caso di errore diverso da 0 viene costruita una risposta di errore, altrimenti si procede con il popolamento
        if search_result.response.error_code == 0:
            # Read datasource from response
            thread_response['response'] = search_result.response.response
            thread_response['search_query'] = search_result.request
            thread_response['protocol'] = search_result.protocol
            thread_response['error'] = None
            thread_response['error_code'] = 0
        else:
            thread_response['response'] = None
            thread_response['error'] = search_result.response.response
            thread_response['error_code'] = search_result.response.error_code
            thread_response['protocol'] = search_result.protocol
            thread_response['search_query'] = search_result.request

        # Conteggio delle risposte ricevute
        thread_response['total'] = count_results(thread_response['response'])

        # Popolamento delle risposte da inviare al chiamante
        response['responses'].append(thread_response)

    return response


"""

Data sources connector (abstract classes)

"""


class ProductsInfoRetrieverAbstract(ABC):
    """
    Abstract class to access a datasource and search products based on search parameters
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector = None):
        """
        Constructor
        :param name: Nome del retriever
        :param data_source: A dictionary with the configuration of the datasource
        :param id_server: The connector to the associated identification server
        """
        self._data_source = data_source
        self._id_server = id_server
        self._retriever_name = name
        self._url_tail = None
        self._timeout = None
        self._filter_parameters: dict | None = None
        self.response = SearchResponse()
        self.request = None
        self.protocol = None
        self.dummy = False

    @abstractmethod
    def configure(self, filter_params: dict):
        pass

    @staticmethod
    @abstractmethod
    def extract_quicklooks_id(products: dict) -> list[tuple]:
        """
        Will extract the packet ids from the datasource json response
        :param products: Dictionary containing the datasource response
        :return: List of tuples of packet identification. Each list element is a datasource.
        """
        pass

    def _merge_results(self, results: list) -> dict:
        values = dict()
        values['@odata.context'] = "$metadata#Products(Attributes())(Assets())"
        values['value'] = list()
        for result in results:
            values['value'] += result['value']
        return values

    def _process(self):
        """
        Start the task that asks the datasource for a search.
        It populates the internal response variable when done
        :return:
        """
        try:
            if self._filter_parameters is None:
                raise ValueError("Search parameters not set")
            filter_parameters = self._alter_filter_parameters(self._filter_parameters)
            responses = list()
            last_response_size = 1000
            if 'top' in filter_parameters:
                total_top = filter_parameters['top']
            else:
                total_top = sys.maxsize
                # logger.debug(f"TOP non passato: settato valore {total_top}")
            actual_skip = filter_parameters['skip']
            error_code = 0
            safe_counter = 0
            while total_top != 0 and last_response_size >= 1000 and error_code == 0 and safe_counter < 50:
                safe_counter += 1
                filter_parameters['top'] = min(1000, total_top)
                filter_parameters['skip'] = actual_skip
                total_top -= filter_parameters['top']

                filter_string = self._create_filter_string(filter_parameters)
                # logger.debug(f"FILTER STRING:\n{filter_string}")
                if len(filter_string) == 0:
                    error_code = 0
                    responses.append(self._create_empty_response())
                    break
                else:
                    search_url = self._alter_filter_string(filter_string)
                    search_url = self._post_process_url(search_url)
                    self.request = search_url
                    self.protocol = 'ODATA'
                    if not self.dummy:
                        try:
                            response = self._call_for_search(search_url)
                            last_response_size = count_results(response)
                            # logger.debug(f"Numero di elementi nell'ultima risposta: {last_response_size}")
                        except DataSourceError as err:
                            error_code = -1
                            responses.append(str(err))
                            logger.error(err)
                            break
                        except AuthenticationError as err:
                            error_code = -2
                            responses.append(str(err))
                            logger.error(err)
                            break
                        except ClientTimeoutException as err:
                            error_code = -3
                            responses.append("Client timeout")
                            break
                        except Exception as err:
                            error_code = -4
                            _, err, _ = sys.exc_info()
                            logger.error(f"Generic error: {str(err)} : {traceback.format_tb(err.__traceback__)}")
                            responses.append("Generic error")
                            break
                        else:
                            error_code = 0
                            responses.append(self._elaborate_response(response))
                            actual_skip += filter_parameters['top']
            self.response.error_code = error_code
            if error_code != 0:
                self.response.response = responses[-1]
            else:
                if self.dummy:
                    self.response.response = None
                else:
                    self.response.response = self._merge_results(responses)
        except InvalidNameSearchPattern as err:
            self.response.error_code = -6
            self.response.response = str(err)
        except PoolError as err:
            self.response.error_code = -5
            self.response.response = f"Connection release error: {err}"
        except Exception as ex:
            logger.error(str(ex), exc_info=True)
            self.response.error_code = -100
            self.response.response = "Generic error"

    def _elaborate_response(self, response: dict):
        """
        Function to elaborate the response.
        It is called just before the population of the response variable
        It is created originally to host the modification needed to the counter retriever
        :param response: The response to modify
        :returns: The modified version of the response
        """
        return response

    @abstractmethod
    def _create_empty_response(self):
        """
        This abstract function creates an empty response as it is returned from the remote service
        """
        pass

    def _alter_filter_parameters(self, filter_parameters: dict) -> dict:
        """
        This function alter the search parameters dictionary before using it
        It is created originally to host the modification needed to the counter retriever
        :param filter_parameters: The parameters to modify
        :return: The modified search parameters
        """
        return filter_parameters

    def _alter_filter_string(self, filter_string: str) -> str:
        """
        This function modify the filter string before using it
        It is created originally to host the modification needed to the counter retriever.
        To modify the filter string for a datasource specific peculiarity use `~ProductsInfoRetrieverAbstract._filter_string_post_process`
        :param filter_string: The filter string to modify
        :return: The modified version of the filter string
        """
        return filter_string

    def _create_filter_string(self, query_parameters: dict) -> str:
        """
        This creates the mission filter string from the params.
        :param query_parameters: A dictionary containing the query parameters
        :return: string containing the query
        """
        filter_already_started = False
        if 'top' in query_parameters:
            head = f"$expand=Attributes&$top={query_parameters['top']}&$skip={query_parameters['skip']}"
        else:
            head = f"$expand=Attributes&$skip={query_parameters['skip']}"
        tail = f"&$orderby={query_parameters['order']}%20{query_parameters['sort'].lower()}"
        static_filter_string_pieces = self._get_static_filter_string_pieces()
        configured_allowed_missions = CopsiConfiguration.ConfigurationHandler().get_allowed_missions(
            self._retriever_name)
        if len(query_parameters['attributeFilter']) != 0:
            allowed_missions = [m for m in query_parameters['attributeFilter'] if
                                m['missionName'] in configured_allowed_missions]
        else:
            allowed_missions = self._create_sentinel_request_body_parts(configured_allowed_missions)
        if len(allowed_missions) == 0:
            return str()
        for index, mission in enumerate(allowed_missions):
            queryString = self._createMissionQueryStrings(mission).queryString
            if not filter_already_started:
                if len(allowed_missions) > 1:
                    queryString = f"&$filter={static_filter_string_pieces}({queryString}"
                else:
                    queryString = f"&$filter={static_filter_string_pieces}{queryString}"
                filter_already_started = True
                head = head + queryString
            else:
                head = head + f' or {queryString}'
            if index == len(allowed_missions) - 1 and len(allowed_missions) > 1:
                head = head + ")"
        if query_parameters['dateFilter']['contentDate'] is not None or query_parameters['dateFilter'][
            'publicationDate'] is not None:
            queryString = self._generateDateFilter(query_parameters['dateFilter'])
            if not filter_already_started:
                queryString = f"&$filter={static_filter_string_pieces}{queryString}"
                filter_already_started = True
                head = head + queryString
            else:
                head = head + f' and {queryString}'
        if len(query_parameters['geoFilter']) != 0:
            queryString = f"{self._createGeoQueryString(query_parameters['geoFilter'])}"
            if not filter_already_started:
                queryString = f"$filter={static_filter_string_pieces}{queryString}"
                head = head + queryString
            else:
                head = head + f' and {queryString}'

        if query_parameters['name'] is not None and query_parameters['name'] != '':

            odata_query = pattern_to_query(query_parameters['name'], convert_single_pattern_to_odata)
            odata_query = f' and ({odata_query})'
            logger.debug(odata_query)
            head += odata_query

        head += tail
        head = self._filter_string_post_process(head)
        return head

    def _filter_string_post_process(self, query_string):
        """
        Function to modify the filter string for a datasource specific peculiarity
        :param query_string: The string to modify
        :return: the modified version of the query string
        """
        return query_string

    def _get_static_filter_string_pieces(self):
        """
        This functon returns a static piece of query string to attach at the beginning of the query string before using it
        :return: The piece of query string
        """
        return str()

    def _create_sentinel_request_body_parts(self, missions: list) -> list:
        """
        Creates a list of dictionaries containing search parameters dictionary of the specified sentinels.
        It will not add any search parameters though
        :param missions: The missions from which to create the search parameter dictionaries
        :return: A list containing the dictionaries
        """
        mission_queries = list()
        for mission in missions:
            query = dict()
            query['missionName'] = mission
            query['attributes'] = list()
            mission_queries.append(query)
        return mission_queries

    def _call_for_search(self, filter_part: str) -> dict:
        """
        Method to call to start a search
        :param filter_part: This is the search string
        :return: A dictionary containing the response
        """
        call_url = f"{self._data_source['protocol']}://{self._data_source['hostname']}:{self._data_source['tcp_port']}/{self._url_tail}{filter_part}"
        access_token = self._id_server.getAccessToken()
        response = self._call_search_api(url=call_url, token=access_token, timeout=self._timeout)
        return response

    def __zulu_to_datetime(self, zulu_str) -> datetime.datetime | None:
        """
        Convert a Zulu (UTC) date string to a Python datetime object.
        :param zulu_str: Zulu date string in the format 'YYYY-MM-DDTHH:MM:SSZ'
        :returns: A datetime object in UTC timezone
        """
        try:
            return datetime.datetime.strptime(zulu_str, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=datetime.timezone.utc)
        except ValueError:
            try:
                # Fallback to parsing without milliseconds
                return datetime.datetime.strptime(zulu_str, "%Y-%m-%d").replace(tzinfo=datetime.timezone.utc)
            except ValueError as e:
                print(f"Error converting string to datetime: {e}")
                return None

    def __datetime_to_zulu(self, dt) -> str:
        """
        Convert a Python datetime object to a Zulu (UTC) date string.
        :param dt: A datetime object
        :returns: Zulu date string in the format 'YYYY-MM-DDTHH:MM:SSZ'
        """
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        elif dt.tzinfo != datetime.timezone.utc:
            dt = dt.astimezone(datetime.timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    def _get_configured_date_range(self):
        """
        Returns the valid date range associated to the datasource
        :return: the valid date range associated to the datasource
        """
        datasource_date_range = \
            CopsiConfiguration.ConfigurationHandler().getDataSourceConfiguration(id=self._retriever_name)[
                'search_day_range']
        if datasource_date_range == -1:
            return None
        to_return = dict()
        tod = datetime.datetime.now()
        delta = datetime.timedelta(days=datasource_date_range)
        range_start = tod - delta
        tod = self._fit_date_to_end_of_day(tod)
        range_start = self._fit_date_to_beginning_of_day(range_start)
        to_return['end'] = self.__datetime_to_zulu(tod)
        to_return['start'] = self.__datetime_to_zulu(range_start)
        return to_return

    def _fit_date_to_end_of_day(self, _date: datetime) -> datetime:
        """
        Change the time of a date and set it to 23:59:59.999999
        :param _date: The date to modify
        :return: The date set at the end of the day
        """
        return _date.replace(hour=23, minute=59, second=59, microsecond=999999)

    def _fit_date_to_beginning_of_day(self, _date: datetime) -> datetime:
        """
        Change the time of a date and set it to 00:00:00.000000
        :param _date: The date to modify
        :return: The date set at the beginning of the day
        """
        return _date.replace(hour=00, minute=00, second=00, microsecond=000000)

    def _normalize_date(self, _date: dict):
        """
        It will intersect a date with the configured date range.
        It modifies the input parameter
        :param _date: The date to change
        :return: None
        """
        datasource_date_range = \
            CopsiConfiguration.ConfigurationHandler().getDataSourceConfiguration(id=self._retriever_name)[
                'search_day_range']
        if datasource_date_range == -1:
            return
        today = datetime.datetime.now()
        delta = datetime.timedelta(days=datasource_date_range)
        range_start = today - delta
        today = self._fit_date_to_end_of_day(today)
        range_start = self._fit_date_to_beginning_of_day(range_start)
        # Se start o end non sono stati passati, vanno inizializzati a None per essere poi popolati durante la normalizzazione
        if 'start' not in _date:
            _date['start'] = None
        if 'end' not in _date:
            _date['end'] = None
        normalized_interval = self._intersect_dates(_date['start'],
                                                    _date['end'],
                                                    self.__datetime_to_zulu(range_start),
                                                    self.__datetime_to_zulu(today))
        if normalized_interval is None:
            raise DateOutOfRangeException("Date ot of range")
        _date['start'] = normalized_interval[0]
        _date['end'] = normalized_interval[1]

    def _intersect_dates(self, date_1_start_str: str, date_1_end_str: str, date_2_start_str: str,
                         date_2_end_str: str) -> tuple[str, str]:
        """
        Intersects two date ranges.
        The inputs and the output are strings in the following format: %Y-%m-%dT%H:%M:%S.%fZ
        :param date_1_start_str: The start date of the first range
        :param date_1_end_str: The end date of the first range
        :param date_2_start_str: The start date of the second range
        :param date_2_end_str: The end date of the second range
        :return: A tuple containing the start and the end of the intersection. None if the intersection is empty.
        """
        # Se i valori di start o end non sono stati popolati, allora vengono settati di default
        # ai valori del margine
        if date_1_start_str is None:
            date_1_start_str = date_2_start_str
        if date_1_end_str is None:
            date_1_end_str = date_2_end_str
        date_1_start = self.__zulu_to_datetime(date_1_start_str)
        date_1_end = self.__zulu_to_datetime(date_1_end_str)
        date_2_start = self.__zulu_to_datetime(date_2_start_str)
        date_2_end = self.__zulu_to_datetime(date_2_end_str)
        if date_1_start < date_2_start:
            date_1_start = date_2_start
        if date_1_end > date_2_end:
            date_1_end = date_2_end
        if date_1_end < date_1_start:
            return None
        else:
            return self.__datetime_to_zulu(date_1_start), self.__datetime_to_zulu(date_1_end)

    def _call_search_api(self, url, timeout=None, token=None, headers=None):
        """
        Calls the datasource search api
        The token and headers parameter are mutually exclusive and one of them must be populated.
        :param url: The url of the datasource
        :param token: The authentication token to use. Default None
        :param headers: The header of the http request. Default None.
        :return:
        """
        repeat = True
        repeat_count = 0
        response = None
        while repeat:
            repeat = False
            if token is None and headers is None:
                raise ValueError("token and headers parameters cannot be both None")
            if headers is None:
                headers = {
                    'Authorization': f'{self._id_server.authentication_type} {token}',
                }
            try:
                response = requests.get(url=url,
                                        headers=headers,
                                        verify=False,
                                        timeout=timeout)
            except requests.ConnectionError as e:
                logger.error(f"Connection refused: {str(e)}")
                raise DataSourceError("Connection refused")
            except requests.exceptions.ReadTimeout as e:
                logger.error(f"Client timeout: {str(e)}")
                raise ClientTimeoutException()
            finally:
                if response is not None:
                    if response.status_code in (500, 503) and repeat_count < 5:
                        repeat_count += 1
                        repeat = True
                        logger.debug(f'-----------------------------------  Error 500 o 503. Retry numero {repeat_count}')
                        time.sleep(5)
                    else:
                        logger.debug(f'Chiamata senza response 500 o 503')
                        actual_url = response.history[0].url if response.history else response.url
                        # logger.debug(f"ACTUAL URL: {actual_url}")
                        actual_headers = response.request.headers
                        # logger.debug(f"ACTUAL HEADERS {actual_headers}")
                        debug_curl_command = f'CURL FOR TESTING:\ncurl "{actual_url}"'
                        for k, v in actual_headers.items():
                            debug_curl_command += f' --header "{k}: {v}"'
                        logger.debug(f'CURL FOR TESTING:\n{debug_curl_command}')

        if response.status_code != 200:
            logger.error(f"Http error while calling datasource: {response.status_code}. {response.text}")
            raise DataSourceError(f"Http error: {response.status_code}")
        # The following is to address that sometimes the DataSource server returns a page with 404 error message, but the http error is 200
        if 'text/html' in response.headers.get('Content-Type', ''):
            logger.error(f"Error retrieving data from datasource: html page got.")
            raise DataSourceError(f"Error retrieving data from datasource: html page got.")
        return response.json()

    def _post_process_url(self, url: str) -> str:
        """
        Modifies the call url just before using it
        :param url: The url to modify
        :return:  The modified version of the url
        """
        return url

    def _get_illegal_parameters(self, filter_params: dict):
        ## E' stato deciso per il momento di non fare verifiche sui parametri di ricerca perché saranno gli stessi per tutti
        ## Ho deciso di lasciare commentato il codice della verifica in caso venga riattivato in futuro

        # illegal_parameters = list()
        # for p in list(filter_params.keys()):
        #     if p not in self._data_source['filter_parameters']:
        #         illegal_parameters.append(p)
        # return illegal_parameters
        return list()

    def _getStringQueryString(self, field_name: str, value: str) -> str:
        """
        Creates an Odata string of a string search attribute
        :param field_name: The name of the attribute
        :param value: The value of the attribute
        :return: The odata string
        """
        encoded_value = urllib.parse.quote(value)
        search_string = f"Attributes/OData.CSC.StringAttribute/any(att:att/Name eq '{field_name}' and att/OData.CSC.StringAttribute/Value eq '{encoded_value}')"
        return search_string

    def _getIntegerQueryString(self, field_name: str, value: int):
        """
        Creates an Odata string of an integer search attribute
        :param field_name: The name of the attribute
        :param value: The value of the attribute
        :return: The odata string
        """
        search_string = f"Attributes/OData.CSC.IntegerAttribute/any(att:att/Name eq '{field_name}' and att/OData.CSC.IntegerAttribute/Value eq {value})"
        return search_string

    def _getArrayQueryString(self, field_name: str, values: tuple):
        """
        Creates an Odata string of an array search attribute
        :param field_name: The name of the attribute
        :param values: The values of the attribute
        :return: The odata string
        """
        total_search_string = str()
        search_string_template = "(Attributes/OData.CSC.StringAttribute/any(att:att/Name eq '{}' and att/OData.CSC.StringAttribute/Value eq '{}'))"
        for index, value in enumerate(values):
            encoded_value = urllib.parse.quote(value)
            partial_search_string = search_string_template.format(field_name, encoded_value)
            if index != len(values) - 1:
                partial_search_string += ' or '
            total_search_string += partial_search_string
        total_search_string = '(' + total_search_string + ')'
        return total_search_string

    def _getNumericIntervalQueryString(self, field_name: str, start: int, end: int):
        """
        Creates an Odata string of a numeric interval search attribute
        :param field_name: The name of the attribute
        :param start: The left end of the range
        :param end: The right end of the range
        :return: The odata string
        """
        search_string = f"Attributes/OData.CSC.DoubleAttribute/any(att:att/Name eq '{field_name}' and att/OData.CSC.DoubleAttribute/Value ge {start}) and Attributes/OData.CSC.DoubleAttribute/any(att:att/Name eq '{field_name}' and att/OData.CSC.DoubleAttribute/Value le {end})"
        return search_string

    def _createAttributeSearchString(self, _attribute: dict) -> str:
        """
        Creates an Odata search string starting from a search parameter dictionary
        :param _attribute: The search parameter dictionary
        :return: The odata string
        :raises UnknownParameterType: if the parameter type is not known
        """
        attribute_type = _attribute['valueType']
        if attribute_type == 'string' or attribute_type == 'substring':
            return self._getStringQueryString(_attribute['name'], _attribute['value'])
        elif attribute_type == 'integer':
            return self._getIntegerQueryString(_attribute['name'], _attribute['value'])
        elif attribute_type == 'array':
            return self._getArrayQueryString(_attribute['name'], _attribute['value'])
        elif attribute_type == 'range':
            return self._getNumericIntervalQueryString(_attribute['name'],
                                                       _attribute['value'][0],
                                                       _attribute['value'][1])
        else:
            raise UnknownParameterType(attribute_type)

    def _createMissionQueryStrings(self, mission: dict) -> Mission:
        """
        Creates a mission odata query string containing th name of the mission and the associated search attributes
        :param mission: Dictionary containing the mission search parameters
        :return: the Odata search string
        """
        missionQueryStrings = str()
        missionQueryStrings += f"(Attributes/OData.CSC.StringAttribute/any(att:att/Name eq 'platformShortName' and att/OData.CSC.StringAttribute/Value eq '{mission['missionName']}')"
        for _mission in mission['attributes']:
            missionQueryStrings += f" and {self._createAttributeSearchString(_mission)}"
        missionQueryStrings += ')'
        return Mission(mission['missionName'], missionQueryStrings)

    # def _createGeoQueryString(self, polygons: list):
    #     """
    #     Generates a geographic Odata search string from a list of polygons
    #     The search string is a POLYGON type. The first polygon of the input list is the main one, the following are the
    #     subtraction polygons
    #     :param polygons: The polygons from which to create the Odata POLYGON search string
    #     :return: The Odata search string
    #     """
    #     logger.debug(f"GEO STRING: {polygons}")
    #     coordinatesString = str()
    #     for index3, polygon in enumerate(polygons):
    #         if index3 == 0:
    #             coordinatesString += '('
    #         for index2, coordinateCouple in enumerate(polygon):
    #             if index2 == 0:
    #                 coordinatesString += '('
    #             coordinatesString += f"{coordinateCouple[0]} {coordinateCouple[1]}"
    #             if index2 != len(polygon) - 1:
    #                 coordinatesString += ','
    #             else:
    #                 coordinatesString += ')'
    #         if index3 == len(polygons) - 1:
    #             coordinatesString += ')'
    #         else:
    #             coordinatesString += ','
    #     toReturn = f"OData.CSC.Intersects(area=geography'SRID=4326;POLYGON{coordinatesString}')"
    #     return toReturn

    def _createGeoQueryString(self, multipolygon: list) -> str:
        """
        Function that creates the geographic part of the odata query string
        :param multipolygon: List of polygons composing the multipolygon
        :return: an odata geographic query string
        """
        # logger.debug(f"GEO STRING: {multipolygon}")
        coordinatesString = str()
        for index3, polygon_composition in enumerate(multipolygon):
            if index3 == 0:
                coordinatesString += '('
            for index4, polygon in enumerate(polygon_composition):
                if index4 == 0:
                    coordinatesString += '('
                for index2, coordinateCouple in enumerate(polygon):
                    if index2 == 0:
                        coordinatesString += '('
                    coordinatesString += f"{coordinateCouple[0]} {coordinateCouple[1]}"
                    if index2 != len(polygon) - 1:
                        coordinatesString += ','
                    else:
                        coordinatesString += ')'
                if index4 == len(polygon_composition) - 1:
                    coordinatesString += ')'
            if index3 == len(multipolygon) - 1:
                coordinatesString += ')'
            else:
                coordinatesString += ','
        toReturn = f"OData.CSC.Intersects(area=geography'SRID=4326;MULTIPOLYGON{coordinatesString}')"
        return toReturn

    def _is_time_present(self, date_string):
        """
        Check if a date string has the time part.
        :param date_string: Date string in ISO format
        :return: True if the time is present, False otherwise
        """
        if 'T' in date_string and 'Z' in date_string:
            return True
        return False

    def _generateDateFilter(self, dataFilter: dict):
        """
        Generate an Odata date search string.
        It operates differently between contentDate and publicationDate because the first one is a range and the former is a date.
        The contentDate search will look for date ranges than intersects with the requested one
        The publicationDate search will look for dates in the requested range
        :param dataFilter: Date dictionary containing the date range.
        :return:
        """
        contentDateFilter = None
        publicationDateFilter = None
        filterString = str()
        if 'contentDate' in dataFilter and dataFilter['contentDate'] not in [None, ""]:
            start_date = dataFilter['contentDate']['start']
            end_date = dataFilter['contentDate']['end']

            if None not in (start_date, end_date):
                start_date_template = "(ContentDate/Start ge {} and ContentDate/Start le {})"
                end_date_template = "(ContentDate/End ge {} and ContentDate/End le {})"
                both_date_template = "(ContentDate/Start le {} and ContentDate/End ge {})"
                both_date_query = both_date_template.format(start_date, end_date)
                start_date_query = start_date_template.format(dataFilter['contentDate']['start'],
                                                              dataFilter['contentDate']['end'])
                end_date_query = end_date_template.format(dataFilter['contentDate']['start'],
                                                          dataFilter['contentDate']['end'])
                contentDateFilter = f"{both_date_query} or {start_date_query} or {end_date_query}"
            elif start_date is not None:
                contentDateFilter = f"(ContentDate/End ge {start_date})"
            else:
                contentDateFilter = f"(ContentDate/Start le {end_date})"

        if 'publicationDate' in dataFilter and dataFilter['publicationDate'] not in [None, ""]:
            start_date = dataFilter['publicationDate']['start']
            end_date = dataFilter['publicationDate']['end']
            if start_date is not None and self._is_time_present(start_date):
                start_date_template = "PublicationDate ge {}"
            else:
                start_date_template = "PublicationDate ge {}T00:00:00.000Z"
            if end_date is not None and self._is_time_present(end_date):
                end_date_template = "PublicationDate le {}"
            else:
                end_date_template = "PublicationDate le {}T23:59:59.999Z"
            start_date_query = str()
            end_date_query = str()
            or_string = str()
            if start_date is not None:
                start_date_query = start_date_template.format(dataFilter['publicationDate']['start'])
            if end_date is not None:
                end_date_query = end_date_template.format(dataFilter['publicationDate']['end'])
            if start_date is not None and end_date is not None:
                or_string = " and "
            publicationDateFilter = start_date_query + or_string + end_date_query

        if contentDateFilter and publicationDateFilter:  # Case 1: str1 and str2 are populated
            filterString = f"(({contentDateFilter}) and {publicationDateFilter})"
        elif contentDateFilter and (
                not publicationDateFilter or publicationDateFilter.strip() == ""):  # Case 2: str1 is populated but str2 is empty or None
            filterString = f"({contentDateFilter})"
        elif publicationDateFilter and (
                not contentDateFilter or contentDateFilter.strip() == ""):  # Case 3: str2 is populated but str1 is empty or None
            filterString = f"({publicationDateFilter})"
        return filterString



class SearchParameters:
    """
    A class containing the base search parameters
    """

    def __init__(self, query_params: dict, top: int, skip: int, order_by: str, sort: str):
        """
        Constructor
        :param query_params: The search parameters
        :param top: How many result to return
        :param skip: How many results to skip
        """
        self.query_params = query_params
        self.top = top
        self.skip = skip
        self.order_by = order_by
        self.sort = sort


class SearchResponse:
    """
    This class contains the data returned by a call Thread
    """

    def __init__(self):
        """
        Constructor
        """
        self.error_code = 0
        self.response = None

    def __str__(self):
        return f"Error: {self.error_code}\nResponse: {self.response}\n"


class ProductsInfoRetriever(ProductsInfoRetrieverAbstract, ABC, Thread):
    """
    This abstract class is a specialization of ProductsInfoRetrieverAbstract and also a Thread
    It has the same purpose of the base class, only specializes something
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector = None):
        """
        Constructor
        :param data_source: A dictionary with the configuration of the datasource
        :param id_server: The connector to the associated identification server
        """
        ProductsInfoRetrieverAbstract.__init__(self, name, data_source, id_server)
        ABC.__init__(self)
        Thread.__init__(self)

    def configure(self, filter_params: dict):
        """
        This method configure the search task
        :param filter_params: A SearchParameters instance
        :return:
        """
        self._filter_parameters = filter_params
        if 'publicationDate' in self._filter_parameters['dateFilter'].keys() and self._filter_parameters['dateFilter'][
            'publicationDate'] is not None:
            self._normalize_date(self._filter_parameters['dateFilter']['publicationDate'])
        else:
            normalized_date = self._get_configured_date_range()
            if normalized_date is not None:
                self._filter_parameters['dateFilter']['publicationDate'] = normalized_date

        if 'contentDate' in self._filter_parameters['dateFilter'].keys() and self._filter_parameters['dateFilter'][
            'contentDate'] is not None:
            if 'start' in self._filter_parameters['dateFilter']['contentDate'] and \
                    self._filter_parameters['dateFilter']['contentDate']['start'] is not None:
                if not self._is_time_present(self._filter_parameters['dateFilter']['contentDate']['start']):
                    self._filter_parameters['dateFilter']['contentDate']['start'] = \
                        self._filter_parameters['dateFilter']['contentDate']['start'] + "T00:00:00.000000Z"
            if 'end' in self._filter_parameters['dateFilter']['contentDate'] and \
                    self._filter_parameters['dateFilter']['contentDate']['end'] is not None:
                if not self._is_time_present(self._filter_parameters['dateFilter']['contentDate']['end']):
                    self._filter_parameters['dateFilter']['contentDate']['end'] = \
                        self._filter_parameters['dateFilter']['contentDate']['end'] + "T23:59:59.999999Z"

    def _create_empty_response(self):
        """
        Overrides :class: ProductsInfoRetrieverAbstract
        """
        empty_response = dict()
        empty_response['@odata.context'] = '$metadata#Products(Attributes())'
        empty_response['value'] = []
        return empty_response

    @abstractmethod
    def run(self):
        pass


class QuickViewRetriever(ABC, Thread):
    """
    This class is a Thread used to retrieve Quick Looks from a datasource
    """

    def __init__(self, data_source: dict, id_server: IdentificationServerConnector = None):
        """
        Constructor
        :param data_source: A dictionary with the configuration of the datasource
        :param id_server: The connector to the associated identification server
        """
        self.data_source = data_source
        self._id_server = id_server
        ABC.__init__(self)
        Thread.__init__(self)
        self.product_id = None
        self.response = None

    @abstractmethod
    def run(self):
        pass

    def configure(self, product_id: str):
        """
        This method configure the search task
        :param product_id: A SearchParameters instance
        :return:
        """
        self.product_id = product_id

    def _call_for_QL(self, url, token=None, headers=None) -> bytes:
        """
        Calls the datasource to retrieve a QuickLook using a specific url
        :param url: The download url
        :param token: The authentication token
        :param headers: The call http headers
        :return: A buffer containing the QuickLook
        """
        logger.debug(f"Call for QL with url {url}")
        if headers is None:
            headers = {
                'Authorization': f'{self._id_server.authentication_type} {token}',
            }

        with requests.get(url, headers=headers, stream=True) as r:
            try:
                r.raise_for_status()
                image_bytes = b""
                for chunk in r.iter_content(chunk_size=8192):
                    image_bytes += chunk
            except requests.ConnectionError as e:
                logger.error(f"Connection refused: {str(e)}")
                raise DataSourceError("Connection refused")
            except Exception as e:
                logger.error(f"Connection error: {str(e)}")
                raise DataSourceError("Connection error")
            if r.status_code != 200:
                logger.error(f"Http error while calling datasource: {r.status_code}")
                raise DataSourceError(f"Http error: {r.status_code}")
            # The following is to address that the DataSource server returns a page with 404 error message, but the http error is 200
            if 'text/html' in r.headers.get('Content-Type', ''):
                logger.error(f"Error retrieving data from datasource: html page got.")
                raise DataSourceError(f"Error retrieving data from datasource: html page got.")
        return image_bytes


class TotalCountRetriever(ProductsInfoRetrieverAbstract, ABC, Thread):
    """
    This class is a specialization of ProductsInfoRetrieverAbstract and also a Thread
    It represent a task to look for the total number of elements in a specific search
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        """
        Constructor
        :param data_source: A dictionary with the configuration of the datasource
        :param id_server: The connector to the associated identification server

        """
        ProductsInfoRetrieverAbstract.__init__(self, name, data_source, id_server)
        ABC.__init__(self)
        Thread.__init__(self)

    def configure(self, filter_params: dict):
        """
        This method configure the search task
        :param filter_params: A SearchParameters instance
        :return:
        """
        self._filter_parameters = filter_params
        if 'publicationDate' in self._filter_parameters['dateFilter'].keys() and self._filter_parameters['dateFilter'][
            'publicationDate'] is not None:
            self._normalize_date(self._filter_parameters['dateFilter']['publicationDate'])
        else:
            last_week = self._get_configured_date_range()
            if last_week is not None:
                self._filter_parameters['dateFilter']['publicationDate'] = last_week

    def _create_empty_response(self):
        """
        Overrides :class: ProductsInfoRetrieverAbstract._create_empty_response
        Returns the zero value, compatible to an empty response number of elements
        :return:
        """
        return 0

    @abstractmethod
    def run(self):
        pass


"""

Product downloader

"""


class DownloadCredentials:
    def __init__(self):
        self.username = None
        self.password = None
        self.client_id = None
        self.client_secret = None


class TokenDoesNotExist(Exception):
    pass


class TokenExpired(Exception):
    pass


class ProductDownloader(ABC):
    """
    Class of a specific retriever used to download a product from a datasource
    """

    def __init__(self, datasource_configuration: dict, id_server: IdentificationServerConnector = None):
        """
        Constructor
        :param datasource_configuration: Dictionary containing the datasource configuration
        :param id_server: Connector to the identification server
        """
        self._url_tail: str | None = None
        self._url: str = f"{datasource_configuration['protocol']}://{datasource_configuration['hostname']}:{datasource_configuration['tcp_port']}/"
        self._id_server = id_server
        self._auth_on_redirect = False

    def _get(self, url: str, headers: dict | None) -> bytes:
        """
        Download a product from a datasource
        :param url: The url of the download service
        :param headers: The http headers
        :return: A buffer containing the product
        """
        repeat = True
        repeat_count = 0
        while repeat:
            repeat = False
            with requests.get(url, headers=headers, stream=True, verify=False, allow_redirects=False) as r:
                actual_url = r.history[0].url if r.history else r.url
                logger.debug(f"ACTUAL URL: {actual_url}")
                actual_headers = r.request.headers
                logger.debug(f"ACTUAL HEADERS {actual_headers}")
                debug_curl_command = f'CURL FOR TESTING:\ncurl "{actual_url}"'
                for k, v in actual_headers.items():
                    debug_curl_command += f' --header "{k}: {v}"'
                # logger.debug(f'CURL FOR TESTING:\n{debug_curl_command}')
                if r.status_code == 200:
                    for chunk in r.iter_content(1024):
                        yield chunk
                elif r.status_code == 404:
                    raise ProductNotFoundError()
                elif r.status_code == 401:
                    raise DatasourceAuthenticationError()
                elif r.status_code in (301, 302, 307):
                    redirecting_url = r.headers['Location']
                    if not redirecting_url.startswith("https://"):
                        parsed = urlparse(url)
                        protocol = parsed.scheme
                        hostname = parsed.hostname
                        port = f":{parsed.port}" if parsed.port else ""
                        redirecting_url = f"{protocol}://{hostname}{port}" + redirecting_url

                    logger.debug(f"Redirecting to {redirecting_url}")
                    if self._auth_on_redirect:
                        yield from self._get(redirecting_url, headers)
                    else:
                        yield from self._get(redirecting_url, None)
                elif r.status_code in (500, 504) and repeat_count < 1:
                    logger.debug(f"Errore {r.status_code}. Retrying")
                    repeat = True
                    repeat_count += 1
                    time.sleep(5)
                    continue
                else:
                    logger.debug(f"Error: {r.status_code}")
                    if r.status_code != 200:
                        logger.debug(f'Datasource answered with code {r.status_code}')
                        raise ServerError(r.status_code)

    def _update_tokens(self, session_id: str, credentials: DownloadCredentials):
        access_token, refresh_token, access_token_expiration, refresh_token_expiration = self._id_server.login(
            username=credentials.username,
            password=credentials.password,
            client_id=credentials.client_id,
            client_secret=credentials.client_secret)
        CopsiConfiguration.ConfigurationHandler().refresh_download_tokens(session_id=session_id,
                                                                          refresh_token=refresh_token,
                                                                          access_token=access_token,
                                                                          access_token_expiration=access_token_expiration,
                                                                          refresh_token_expiration=refresh_token_expiration,
                                                                          auth_server=self._id_server.name)

    def _get_token(self, session_id: str) -> str:
        access_token, expiration = CopsiConfiguration.ConfigurationHandler().get_access_token(session_id=session_id,
                                                                                              auth_server=self._id_server.name)
        if access_token is None:
            raise TokenDoesNotExist()
        access_token_expired = (int(expiration) < round(time.time()) + 30) and expiration != -1
        if access_token_expired:
            raise TokenExpired()
        return access_token

    def downloader(self, _id: str, session_id: str = None, credentials: DownloadCredentials = None):
        """
        Generator to return the product in bytes chunks
        :param credentials:
        :param session_id:
        :param _id: The id of the product to download
        :return: The buffer chunk
        """
        if session_id is None:
            logger.debug(f"Start downloading of {_id}")
            token = self._id_server.getAccessToken()
            # logger.debug(f"Token read for download: {token}")
            headers = {'Authorization': f'{self._id_server.authentication_type} {token}'}
            url = self._url + self._url_tail.format(_id)
            logger.debug(f"Download url: {url}")
            yield from self._get(url, headers)
        else:
            if credentials is not None:
                try:
                    self._update_tokens(session_id=session_id, credentials=credentials)
                except AuthenticationError as ex:
                    logger.debug(f"Download authentication failed for user {credentials.username}")
                    raise ex
            try:
                access_token = self._get_token(session_id=session_id)
            except TokenExpired as ex:
                logger.debug(f"Token expired for session {session_id}")
                raise ex
            except TokenDoesNotExist as ex:
                logger.debug(f"Token not found for session {session_id}")
                raise ex
            logger.debug(f"Start downloading of {_id}")
            headers = {'Authorization': f'{self._id_server.authentication_type} {access_token}'}
            url = self._url + self._url_tail.format(_id)
            logger.debug(f"Download url: {url}")
            yield from self._get(url, headers)


"""

Data sources connector (concrete classes)

"""


class MockQuickViewRetriever(QuickViewRetriever):
    def run(self):
        self.response = None


class BasicProductInfoRetriever(ProductsInfoRetriever, ABC):
    """
    Basic retriever which call for a product search
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector = None):
        ProductsInfoRetriever.__init__(self, name, data_source, id_server)
        ABC.__init__(self)

    def run(self):
        """
        Start the asynchronous task to ask the datasource for a search.
        It populates the internal response variable when done
        :return:
        """
        self._process()

    @staticmethod
    def extract_quicklooks_id(products: dict) -> list[tuple]:
        """
        Overrides :class: ProductsInfoRetriever.extract_quicklooks_id
        """
        ids = list()
        if products is not None:
            for product in products['value']:
                ids.append((product['Id'], None))
        return ids


"""

Concrete Retrievers

"""


class BasicTotalCountRetriever(TotalCountRetriever):
    """
    Basic retriever which count for a specific search result number
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        TotalCountRetriever.__init__(self, name, data_source, id_server)
        ABC.__init__(self)
        self._timeout = 120

    def _elaborate_response(self, response: dict):
        """
        Overrides :class: ProductsInfoRetrieverAbstract._elaborate_response
        """
        return response["@odata.count"]

    def _alter_filter_parameters(self, filter_parameters: dict) -> dict:
        """
        Overrides :class: ProductsInfoRetrieverAbstract._alter_filter_parameters
        """
        counter_filter_parameters = copy.deepcopy(self._filter_parameters)
        counter_filter_parameters['top'] = 1
        return counter_filter_parameters

    def _alter_filter_string(self, filter_string: str | None) -> str | None:
        """
        Overrides :class: ProductsInfoRetrieverAbstract._alter_filter_string
        """
        search_url = f"$count=true"
        if filter_string is not None and len(filter_string) != 0:
            search_url += f"&{filter_string}"
            return search_url
        else:
            return filter_string

    @staticmethod
    def extract_quicklooks_id(products: dict) -> list[tuple]:
        """
        Overrides :class: ProductsInfoRetriever.extract_quicklooks_id
        It does nothing because we don't need the QL while counting the results
        """
        to_return = list()
        to_return.append(tuple())
        return to_return

    def run(self):
        """
        Start the asynchronous task to ask the datasource for a search.
        It populates the internal response variable when done
        :return:
        """
        self._process()


"""

DATA SOURCES ABSTRACT FACTORY

"""


class DataSourceConnectorAbstractFactory(ABC):
    """
    Abstract factory for the DataSources connectors
    """

    def __init__(self, name: str, identification_server_id, datasource_configuration_id):
        """
        Constructor
        :param name: Id of the factory
        """
        self._name = name
        configuration_handler = CopsiConfiguration.ConfigurationHandler()
        self._dataSourceConfiguration = configuration_handler.getDataSourceConfiguration(identification_server_id)
        self._identification_server = configuration_handler.getIdServerConfiguration(datasource_configuration_id)

    @staticmethod
    def getSourceConnectorFactory(name: str):
        """
        Static method to retrieve a concrete factory
        :param name: The id of the concrete factory
        :return: A concrete factory
        :raises: DataSourceError if the specified datasource does not exist
        """
        logger.debug("AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")
        if name == 'prip_mock':
            return MockDataSourceConnectorFactory('mock')
        elif name == 'S2B PRIP CAPGEMINI TEST':
            return S2BTestDataSourceConnectorFactory('S2B')
            return S2BTestDataSourceConnectorFactory('S2B')
        elif name == 'S2B PRIP CAPGEMINI':
            return S2BOPEDataSourceConnectorFactory('S2B OPE')
        elif name == 'S3A PRIP ACRI TEST':
            return S3ATestDataSourceConnectorFactory('S3A')
        elif name == 'S3A PRIP ACRI':
            return S3AOPEDataSourceConnectorFactory('S3A OPE')
        elif name == 'S3B PRIP SERCO TEST':
            return S3BTestDataSourceConnectorFactory('S3B')
        elif name == 'S3B PRIP SERCO':
            return S3BOPEDataSourceConnectorFactory('S3B OPE')
        elif name == 'S1A PRIP SERCO':
            return S1AOPEDataSourceConnectorFactory('S1A OPE')
        elif name == 'S1C PRIP SERCO':
            return S1CSercoDataSourceConnectorFactory('S1C SERCO')
        elif name == 'S1A PRIP SERCO TEST':
            return S1ATestDataSourceConnectorFactory('S1A')
        elif name == 'S5P PRIP DLR':
            return S5PDataSourceConnectorFactory('S5P')
        elif name == 'S2A PRIP ATOS TEST':
            return S2ATestDataSourceConnectorFactory('S2A')
        elif name == 'S2A PRIP ATOS':
            return S2AOPEDataSourceConnectorFactory('S2A OPE')
        elif name == 'S2C PRIP ATOS TEST':
            return S2CTestDataSourceConnectorFactory('S2C')
        elif name == 'S2C PRIP ATOS':
            return S2COPEDataSourceConnectorFactory('S2C OPE')
        elif name == 'CDSE':
            return CDSEDataSourceConnectorFactory('CDSE')
        elif name == 'S1D PRIP SERCO':
            return S1DDataSourceConnectorFactory('S1D GSS')
        elif name == 'LTA ACRI':
            return ACRIDataSourceConnectorFactory('ACRI')
        elif name == 'LTA WERUM':
            return WERUMDataSourceConnectorFactory('WERUM')
        elif name == 'LTA CLOUDFERRO':
            return CLOUDFERRODataSourceConnectorFactory('CLOUDFERRO')
        elif name == 'LTA S5P DLR':
            return LTAS5PDataSourceConnectorFactory('LTA_S5P')
        elif name == 'LTA EXPRIVIA S1':
            return EXPRIVIAS1DataSourceConnectorFactory('EXPRIVIA_S1')
        elif name == 'LTA EXPRIVIA S2':
            return EXPRIVIAS2DataSourceConnectorFactory('EXPRIVIA_S2')
        elif name == 'LTA EXPRIVIA S3':
            return EXPRIVIAS3DataSourceConnectorFactory('EXPRIVIA_S3')
        elif name == 'EUP CATALOGUE':
            return EupCatalog2DataSourceConnectorFactory('EupCatalog2')
        elif name == 'S1C WERUM REF':
            return S1CWERUMREFDataSourceConnectorFactory('S1C WERUM REF')
        elif name == 'S1C PRIP WERUM':
            return S1CWERUMOPEDataSourceConnectorFactory('S1C WERUM')
        elif name == 'MISSION PLANNING':
            return MissionPlanningDataSourceConnectorFactory('MissionPlanning')
        elif name == 'S3B PRIP TPZ':
            return S3BTPZDataSourceConnectorFactory('S3B TPZ OPE')
        elif name == 'AUXIP':
            return AuxipDataSourceConnectorFactory('AUXIP')
        elif name == 'S3 OL2 REPRO PRIP':
            return ReproDataSourceConnectorFactory('REPRO')
        elif name == 'GSS':
            return GSSDataSourceConnectorFactory('GSS')
        else:
            raise DataSourceError(f"Datasource not known:{name}")

    @abstractmethod
    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        """
        Abstract method to retrieve the authorization server connector for this datasource
        :return: A concrete IdentificationServerConnector instance
        """
        pass

    @abstractmethod
    def getProductInfoRetriever(self) -> ProductsInfoRetrieverAbstract:
        """
        Abstract method to retrieve a thread to search for products
        :return: A concrete ProductsInfoRetrieverAbstract instance
        """
        pass

    @abstractmethod
    def getTotalCountRetriever(self) -> ProductsInfoRetrieverAbstract:
        """
         Abstract method to retrieve a thread to count the products
         :return: A concrete ProductsInfoRetrieverAbstract instance
         """
        pass

    @abstractmethod
    def getProductDownloader(self) -> ProductDownloader:
        """
         Abstract method to retrieve a downloader to download a product
         :return: A concrete ProductDownloader instance
         """
        pass


"""

CONCRETE CLASSES

"""

"""

MOCK CONCRETE CLASSES

"""


class MockProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the mock service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "prip_api/odata/v1/Products?"


class MockTotalCountRetriever(BasicTotalCountRetriever):
    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "prip_api/odata/v1/Products?"


class MockDownloader(ProductDownloader):
    def __init__(self, datasource_configuration: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, datasource_configuration, id_server)
        self._url_tail = 'e2e/odata/v1/Products({})/$value'

    def downloader(self, _id: str):
        yield b''


class MockDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for the test datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: name of the factory
        """
        super().__init__(name, "mock", "mock")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return MockIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockProductInfoRetriever("mock", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockTotalCountRetriever("mock", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockDownloader(self._dataSourceConfiguration, idServer)


"""

S1A CONCRETE CLASSES

"""


class S1AProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the S3B service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "e2e/odata/v1/Products?"

    def _create_filter_string(self, query_parameters: dict):
        """
        This creates the mission filter string from the params.
        In this instance it will also replace the ' character with %27
        :param query_parameters: A dictionary containing the query parameters
        :return: string containing the query
        """
        query_string = super()._create_filter_string(query_parameters)
        query_string = query_string.replace("'", "%27")
        return query_string


class S1AOPEProductInfoRetriever(BasicProductInfoRetriever):
        """
        Implementation of the BasicProductInfoRetriever for the S3B service
        """

        def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
            super().__init__(name, data_source, id_server)
            self.__filter_record = True
            self._url_tail = "odata/v1/Products?"

        def configure(self, filter_params: dict):
            self.__filter_record = True

            if len(filter_params['attributeFilter']) != 0 and filter_params['attributeFilter'][0]['flags']:
                tags = tags_to_dict(filter_params['attributeFilter'][0]['flags'])
                if 'report' in tags:
                    if tags['report'].lower() == 'true':
                        self.__filter_record = False
            super().configure(filter_params)

        def _get_static_filter_string_pieces(self):
            if self.__filter_record:
                return "endswith(Name,%27zip%27) and "
            else:
                return ''

        def _create_filter_string(self, query_parameters: dict):
            """
            This creates the mission filter string from the params.
            In this instance it will also replace the ' character with %27
            :param query_parameters: A dictionary containing the query parameters
            :return: string containing the query
            """
            query_string = super()._create_filter_string(query_parameters)
            query_string = query_string.replace("'", "%27")
            return query_string


class S1ATotalCountRetriever(BasicTotalCountRetriever):
    """
    Implementation of the BasicTotalCountRetriever for the S3B service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "e2e/odata/v1/Products?"

    def _create_filter_string(self, query_parameters: dict):
        """
        This creates the mission filter string from the params.
        In this instance it will also replace the ' character with %27
        :param query_parameters: A dictionary containing the query parameters
        :return: string containing the query
        """
        query_string = super()._create_filter_string(query_parameters)
        query_string = query_string.replace("'", "%27")
        return query_string


class S1AOPETotalCountRetriever(BasicTotalCountRetriever):
    """
    Implementation of the BasicTotalCountRetriever for the S3B service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"

    def _create_filter_string(self, query_parameters: dict):
        """
        This creates the mission filter string from the params.
        In this instance it will also replace the ' character with %27
        :param query_parameters: A dictionary containing the query parameters
        :return: string containing the query
        """
        query_string = super()._create_filter_string(query_parameters)
        query_string = query_string.replace("'", "%27")
        return query_string

    def _get_static_filter_string_pieces(self):
        return "endswith(Name,%27zip%27) and "


class S1AOPEDownloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 'odata/v1/Products({})/$value'


class S1ADownloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 'e2e/odata/v1/Products({})/$value'


class S1ATestDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for S1A datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "S1A", "S1A")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return S1AIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = S1AIdentificationServerConnector(self._name, self._identification_server)
        return S1AProductInfoRetriever("S1A", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = S1AIdentificationServerConnector(self._name, self._identification_server)
        return S1ATotalCountRetriever("S1A", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = S1AIdentificationServerConnector(self._name, self._identification_server)
        return S1ADownloader(self._dataSourceConfiguration, idServer)


class S1AOPEDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for S1A datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "S1A OPE", "S1A OPE")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return S1AIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = S1AIdentificationServerConnector(self._name, self._identification_server)
        return S1AOPEProductInfoRetriever("S1A OPE", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = S1AIdentificationServerConnector(self._name, self._identification_server)
        return S1AOPETotalCountRetriever("S1A OPE", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = S1AIdentificationServerConnector(self._name, self._identification_server)
        return S1AOPEDownloader(self._dataSourceConfiguration, idServer)


"""

S2A CONCRETE CLASSES

"""


class S2AProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the S5P service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self.__filter_record = True
        self._url_tail = "odata/v1/Products?"

    def configure(self, filter_params: dict):
        self.__filter_record = True
        if len(filter_params['attributeFilter']) != 0 and filter_params['attributeFilter'][0]['flags']:
            tags = tags_to_dict(filter_params['attributeFilter'][0]['flags'])
            if 'report' in tags:
                if tags['report'].lower() == 'true':
                    self.__filter_record = False
        super().configure(filter_params)

    def _get_static_filter_string_pieces(self):
        if self.__filter_record:
            return "(endswith(Name,%27jp2%27) or endswith(Name,%27tar%27)) and "
        else:
            return ''


class S2ATotalCountRetriever(BasicTotalCountRetriever):
    """
    Implementation of the BasicTotalCountRetriever for the S5P service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"


class S2ADownloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 'odata/v1/Products({})/$value'


class S2AOPEDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for S2A datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "S2A OPE", "S2A OPE")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return S2AIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = S2AIdentificationServerConnector(self._name, self._identification_server)
        return S2AProductInfoRetriever("S2A OPE", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = S2AIdentificationServerConnector(self._name, self._identification_server)
        return S2ATotalCountRetriever("S2A OPE", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = S2AIdentificationServerConnector(self._name, self._identification_server)
        return S2ADownloader(self._dataSourceConfiguration, idServer)


class S2ATestDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for S2A datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "S2A", "S2A")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return S2AIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = S2AIdentificationServerConnector(self._name, self._identification_server)
        return S2AProductInfoRetriever("S2A", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = S2AIdentificationServerConnector(self._name, self._identification_server)
        return S2ATotalCountRetriever("S2A", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = S2AIdentificationServerConnector(self._name, self._identification_server)
        return S2ADownloader(self._dataSourceConfiguration, idServer)


"""

S2B CONCRETE CLASSES

"""


class S2BProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the S2B service
    """
    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self.__filter_record = True
        self._url_tail = "odata/v1/Products?"

    def configure(self, filter_params: dict):
        self.__filter_record = True
        if len(filter_params['attributeFilter']) != 0 and filter_params['attributeFilter'][0]['flags']:
            tags = tags_to_dict(filter_params['attributeFilter'][0]['flags'])
            if 'report' in tags:
                if tags['report'].lower() == 'true':
                    self.__filter_record = False
        super().configure(filter_params)

    def _get_static_filter_string_pieces(self):
        if self.__filter_record:
            return "(endswith(Name,%27jp2%27) or endswith(Name,%27tar%27)) and "
        else:
            return ''

class S2BTotalCountRetriever(BasicTotalCountRetriever):
    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"


class S2BDownloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 'odata/v1/Products({})/$value'


class S2BTestDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for S2B datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "S2B", "S2B")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return S2BIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = S2BIdentificationServerConnector(self._name, self._identification_server)
        return S2BProductInfoRetriever("S2B", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = S2BIdentificationServerConnector(self._name, self._identification_server)
        return S2BTotalCountRetriever("S2B", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = S2BIdentificationServerConnector(self._name, self._identification_server)
        return S2BDownloader(self._dataSourceConfiguration, idServer)


class S2BOPEDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for S2B datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "S2B OPE", "S2B OPE")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return S2BIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = S2BIdentificationServerConnector(self._name, self._identification_server)
        return S2BProductInfoRetriever("S2B OPE", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = S2BIdentificationServerConnector(self._name, self._identification_server)
        return S2BTotalCountRetriever("S2B OPE", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = S2BIdentificationServerConnector(self._name, self._identification_server)
        return S2BDownloader(self._dataSourceConfiguration, idServer)


"""

S2C CONCRETE CLASSES

"""


class S2CProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the S2C service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"


class S2CTotalCountRetriever(BasicTotalCountRetriever):
    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"


class S2CDownloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 'odata/v1/Products({})/$value'


class S2CTestDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for S2C datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "S2C", "S2C")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return S2CIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = S2CIdentificationServerConnector(self._name, self._identification_server)
        return S2CProductInfoRetriever("S2C", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = S2CIdentificationServerConnector(self._name, self._identification_server)
        return S2CTotalCountRetriever("S2C", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = S2CIdentificationServerConnector(self._name, self._identification_server)
        return S2CDownloader(self._dataSourceConfiguration, idServer)


class S2COPEDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for S2C datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "S2C OPE", "S2C OPE")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return S2CIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = S2CIdentificationServerConnector(self._name, self._identification_server)
        return S2CProductInfoRetriever("S2C OPE", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = S2CIdentificationServerConnector(self._name, self._identification_server)
        return S2CTotalCountRetriever("S2C OPE", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = S2CIdentificationServerConnector(self._name, self._identification_server)
        return S2CDownloader(self._dataSourceConfiguration, idServer)


"""

S3A CONCRETE CLASSES

"""


class S3ATotalCountRetriever(BasicTotalCountRetriever):
    """
    Implementation of the BasicTotalCountRetriever for the S3A service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"


class S3AProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the S3A service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"

    def _getArrayQueryString(self, field_name: str, values: tuple):
        """
        Creates an Odata string of an array search attribute
        :param field_name: The name of the attribute
        :param values: The values of the attribute
        :return: The odata string
        """
        total_search_string = str()
        search_string_template = "Attributes/OData.CSC.StringAttribute/any(att:att/Name eq '{}' and att/OData.CSC.StringAttribute/Value eq '{}')"
        for index, value in enumerate(values):
            partial_search_string = search_string_template.format(field_name, value)
            if index != len(values) - 1:
                partial_search_string += ' or '
            total_search_string += partial_search_string
        if len(values) > 1:
            total_search_string = '(' + total_search_string + ')'
        return total_search_string


class S3ADownloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 'odata/v1/Products({})/$value'
        self._auth_on_redirect = True


class S3ATestDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for S3A datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "S3A", "S3A")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return S3AIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = S3AIdentificationServerConnector(self._name, self._identification_server)
        return S3AProductInfoRetriever("S3A", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = S3AIdentificationServerConnector(self._name, self._identification_server)
        return S3ATotalCountRetriever("S3A", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = S3AIdentificationServerConnector(self._name, self._identification_server)
        return S3ADownloader(self._dataSourceConfiguration, idServer)


class S3AOPEDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for S3A datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "S3A OPE", "S3A OPE")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return S3AIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = S3AIdentificationServerConnector(self._name, self._identification_server)
        return S3AProductInfoRetriever("S3A OPE", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = S3AIdentificationServerConnector(self._name, self._identification_server)
        return S3ATotalCountRetriever("S3A OPE", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = S3AIdentificationServerConnector(self._name, self._identification_server)
        return S3ADownloader(self._dataSourceConfiguration, idServer)


"""

S3B CONCRETE CLASSES

"""


class S3BProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the S3B service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "e2e/odata/v1/Products?"

    def _create_filter_string(self, query_parameters: dict):
        """
        This creates the mission filter string from the params.
        In this instance it will also replace the ' character with %27
        :param query_parameters: A dictionary containing the query parameters
        :return: string containing the query
        """
        query_string = super()._create_filter_string(query_parameters)
        query_string = query_string.replace("'", "%27")
        return query_string


class S3BOPEProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the S3B service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"

    def _create_filter_string(self, query_parameters: dict):
        """
        This creates the mission filter string from the params.
        In this instance it will also replace the ' character with %27
        :param query_parameters: A dictionary containing the query parameters
        :return: string containing the query
        """
        query_string = super()._create_filter_string(query_parameters)
        query_string = query_string.replace("'", "%27")
        return query_string


class S3BTotalCountRetriever(BasicTotalCountRetriever):
    """
    Implementation of the BasicTotalCountRetriever for the S3B service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "e2e/odata/v1/Products?"


class S3BOPETotalCountRetriever(BasicTotalCountRetriever):
    """
    Implementation of the BasicTotalCountRetriever for the S3B service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"

    def _create_filter_string(self, query_parameters: dict):
        """
        This creates the mission filter string from the params.
        In this instance it will also replace the ' character with %27
        :param query_parameters: A dictionary containing the query parameters
        :return: string containing the query
        """
        query_string = super()._create_filter_string(query_parameters)
        query_string = query_string.replace("'", "%27")
        return query_string


class S3BDownloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 'e2e/odata/v1/Products({})/$value'


class S3BOPEDownloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 'odata/v1/Products({})/$value'


class S3BTestDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for S3A datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "S3B", "S3B")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return S3BIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = S3BIdentificationServerConnector(self._name, self._identification_server)
        return S3BProductInfoRetriever("S3B", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = S3BIdentificationServerConnector(self._name, self._identification_server)
        return S3BTotalCountRetriever("S3B", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = S3BIdentificationServerConnector(self._name, self._identification_server)
        return S3BDownloader(self._dataSourceConfiguration, idServer)


class S3BOPEDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for S3A datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "S3B OPE", "S3B OPE")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return S3BIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = S3BIdentificationServerConnector(self._name, self._identification_server)
        return S3BOPEProductInfoRetriever("S3B OPE", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = S3BIdentificationServerConnector(self._name, self._identification_server)
        return S3BOPETotalCountRetriever("S3B OPE", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = S3BIdentificationServerConnector(self._name, self._identification_server)
        return S3BOPEDownloader(self._dataSourceConfiguration, idServer)


"""

S5P CONCRETE CLASSES

"""


class S5PProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the S5P service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "proseo/prip/odata/v1/Products?"

    def _create_filter_string(self, query_parameters: dict):
        """
        This creates the mission filter string from the params.
        In this instance it will also replace the ' character with %27
        :param query_parameters: A dictionary containing the query parameters
        :return: string containing the query
        """
        query_string = super()._create_filter_string(query_parameters)
        query_string = query_string.replace("'", "%27")
        return query_string


class S5PTotalCountRetriever(BasicTotalCountRetriever):
    """
    Implementation of the BasicTotalCountRetriever for the S5P service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "/proseo/prip/odata/v1/Products?"

    def _create_filter_string(self, query_parameters: dict):
        """
        This creates the mission filter string from the params.
        In this instance it will also replace the ' character with %27
        :param query_parameters: A dictionary containing the query parameters
        :return: string containing the query
        """
        query_string = super()._create_filter_string(query_parameters)
        query_string = query_string.replace("'", "%27")
        return query_string


class S5PDownloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = '/proseo/prip/odata/v1/Products({})/$value'


class S5PDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for S5P datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "S5P", "S5P")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return S5PIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = S5PIdentificationServerConnector(self._name, self._identification_server)
        return S5PProductInfoRetriever("S5P", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = S5PIdentificationServerConnector(self._name, self._identification_server)
        return S5PTotalCountRetriever("S5P", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = S5PIdentificationServerConnector(self._name, self._identification_server)
        return S5PDownloader(self._dataSourceConfiguration, idServer)


"""

CDSE CONCRETE CLASSES

"""


class CDSEProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the CDSE service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"

    def _createMissionQueryStrings(self, mission: dict) -> Mission:
        missionQueryStrings = str()
        missionQueryStrings += f"(Collection/Name%20eq%20'{mission['missionName']}'"
        for attributes in mission['attributes']:
            missionQueryStrings += f" and {self._createAttributeSearchString(attributes)}"
        # if len(mission['attributes']) != 0:
        missionQueryStrings += ')'
        return Mission(mission['missionName'], missionQueryStrings)

    def _post_process_url(self, url):
        url += "&$expand=Assets"
        # url = url.replace("$", "%24")
        return url

    @staticmethod
    def extract_quicklooks_id(products: dict) -> list[tuple]:
        ids = list()
        if products is not None:
            for product in products['value']:
                actual_product_id = product['Id']
                actual_ql_id = None
                if product['Assets'] is not None and len(product['Assets']) != 0:
                    for asset in product['Assets']:
                        if asset['Type'] == 'QUICKLOOK':
                            actual_ql_id = asset['Id']
                ids.append((actual_product_id, actual_ql_id))
        return ids


class CDSETotalCountRetriever(BasicTotalCountRetriever):
    """
    Implementation of the BasicTotalCountRetriever for the CDSE service
    """

    def __init__(self, name, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"

    def _post_process_url(self, url):
        # url = url.replace("$", "%24")
        return url


class CDSEQuickViewRetriever(QuickViewRetriever):
    def run(self):
        if self.product_id is None:
            raise ValueError("Product id not set")
        call_url = f"https://{self.data_source['hostname']}/odata/v1/Assets({self.product_id})/$value"
        token = self._id_server.getAccessToken()
        self.response = self._call_for_QL(call_url, token)


class CDSEDownloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 'odata/v1/Products({})/$value'
        self._auth_on_redirect = True


class CDSEDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for CDSE datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "CDSE", "CDSE")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return CDSEIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = CDSEIdentificationServerConnector(self._name, self._identification_server)
        return CDSEProductInfoRetriever("CDSE", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = CDSEIdentificationServerConnector(self._name, self._identification_server)
        return CDSEQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = CDSEIdentificationServerConnector(self._name, self._identification_server)
        return CDSETotalCountRetriever("CDSE", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = CDSEIdentificationServerConnector(self._name, self._identification_server)
        return CDSEDownloader(self._dataSourceConfiguration, idServer)


"""

ACRI CONCRETE CLASSES

"""


class ACRIProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the ACRI service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"

    def _post_process_url(self, url):
        url = url.replace("$", "%24")
        url = url.replace("'", "%27")
        return url

    def _getArrayQueryString(self, field_name: str, values: tuple):
        """
        Creates an Odata string of an array search attribute
        :param field_name: The name of the attribute
        :param values: The values of the attribute
        :return: The odata string
        """
        total_search_string = str()
        search_string_template = "Attributes/OData.CSC.StringAttribute/any(att:att/Name eq '{}' and att/OData.CSC.StringAttribute/Value eq '{}')"
        for index, value in enumerate(values):
            partial_search_string = search_string_template.format(field_name, value)
            if index != len(values) - 1:
                partial_search_string += ' or '
            total_search_string += partial_search_string
        if len(values) > 1:
            total_search_string = '(' + total_search_string + ')'
        return total_search_string


    # def _create_filter_string(self, query_parameters: dict):
    #     filter_already_started = False
    #     logger.info(f"----- Filtro su data: {query_parameters['dateFilter']}")
    #     head = f"$expand=Attributes&$top={query_parameters['top']}&$skip={query_parameters['skip']}"
    #     tail = f"&$orderby={query_parameters['order']}%20{query_parameters['sort'].lower()}"
    #     for mission in query_parameters['attributeFilter']:
    #         queryString = self._createMissionQueryStrings(mission).queryString
    #         if not filter_already_started:
    #             queryString = f"&$filter={queryString}"
    #             filter_already_started = True
    #             head = head + queryString
    #         else:
    #             head = head + f' or {queryString}'
    #     if query_parameters['dateFilter']['contentDate'] is not None or query_parameters['dateFilter']['publicationDate'] is not None:
    #         queryString = self._generateOdataDateFilter(query_parameters['dateFilter'])
    #         if not filter_already_started:
    #             queryString = f"&$filter={queryString}"
    #             filter_already_started = True
    #             head = head + queryString
    #         else:
    #             head = head + f' and {queryString}'
    #     if len(query_parameters['geoFilter']) != 0:
    #         queryString = f"{self._createGeoQueryString(query_parameters['geoFilter'])}"
    #         if not filter_already_started:
    #             queryString = f"&$filter={queryString}"
    #             head = head + queryString
    #         else:
    #             head = head + f' and {queryString}'
    #     if query_parameters['filter'] is not None and query_parameters['filter'] != '':
    #         head += f" and {query_parameters['filter']}"
    #     head += tail
    #     return head
    #
    # def _generateOdataDateFilter(self, dataFilter: dict):
    #     contentDateFilter = None
    #     publicationDateFilter = None
    #     filterString = str()
    #     if 'contentDate' in dataFilter and dataFilter['contentDate'] not in [None, ""]:
    #
    #         start_date = dataFilter['contentDate']['start']
    #         end_date = dataFilter['contentDate']['end']
    #         start_date_template = "ContentDate/Start ge {}T00:00:00.000Z"
    #         end_date_template = "ContentDate/End le {}T23:59:59.999Z"
    #         start_date_query = str()
    #         end_date_query = str()
    #         and_string = str()
    #
    #         if start_date is not None:
    #             start_date_query = start_date_template.format(dataFilter['contentDate']['start'])
    #         if end_date is not None:
    #             end_date_query = end_date_template.format(dataFilter['contentDate']['end'])
    #         if start_date is not None and end_date is not None:
    #             and_string = " and "
    #         contentDateFilter = start_date_query+and_string+end_date_query
    #     if 'publicationDate' in dataFilter and dataFilter['publicationDate'] not in [None, ""]:
    #
    #         start_date = dataFilter['publicationDate']['start']
    #         end_date = dataFilter['publicationDate']['end']
    #         start_date_template = "PublicationDate ge {}T00:00:00.000Z"
    #         end_date_template = "PublicationDate le {}T23:59:59.999Z"
    #         start_date_query = str()
    #         end_date_query = str()
    #         and_string = str()
    #
    #         if start_date is not None:
    #             start_date_query = start_date_template.format(dataFilter['publicationDate']['start'])
    #         if end_date is not None:
    #             end_date_query = end_date_template.format(dataFilter['publicationDate']['end'])
    #         if start_date is not None and end_date is not None:
    #             and_string = " and "
    #         publicationDateFilter = start_date_query + and_string + end_date_query
    #     if contentDateFilter and publicationDateFilter:  # Case 1: str1 and str2 are populated
    #         filterString = f"({contentDateFilter} and {publicationDateFilter})"
    #     elif contentDateFilter and (
    #             not publicationDateFilter or publicationDateFilter.strip() == ""):  # Case 2: str1 is populated but str2 is empty or None
    #         filterString = f"{contentDateFilter}"
    #     elif publicationDateFilter and (
    #             not contentDateFilter or contentDateFilter.strip() == ""):  # Case 3: str2 is populated but str1 is empty or None
    #         filterString = f"{publicationDateFilter}"
    #     return filterString
    #
    # def _createMissionQueryStrings(self, mission: dict) -> Mission:
    #     missionQueryStrings = str()
    #     missionQueryStrings += f"Attributes/OData.CSC.StringAttribute/any(att:att/Name eq 'platformShortName' and att/OData.CSC.StringAttribute/Value eq '{mission['missionName']}')"
    #     for _mission in mission['attributes']:
    #         missionQueryStrings += f" and {ProductsInfoRetrieverAbstract._createAttributeSearchString(_mission)}"
    #     return Mission(mission['missionName'], missionQueryStrings)


class ACRITotalCountRetriever(BasicTotalCountRetriever):
    """
    Implementation of the BasicTotalCountRetriever for the S5P service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"

    def _post_process_url(self, url):
        url = url.replace("$", "%24")
        url = url.replace("'", "%27")
        return url

    # def _create_filter_string(self, query_parameters: dict):
    #     filter_already_started = False
    #     logger.info(f"----- Filtro su data: {query_parameters['dateFilter']}")
    #     head = f"$expand=Attributes&$top={query_parameters['top']}&$skip={query_parameters['skip']}"
    #     tail = f"&$orderby={query_parameters['order']}%20{query_parameters['sort'].lower()}"
    #
    #     for mission in query_parameters['attributeFilter']:
    #         queryString = self._createMissionQueryStrings(mission).queryString
    #         if not filter_already_started:
    #             queryString = f"&$filter={queryString}"
    #             filter_already_started = True
    #             head = head + queryString
    #         else:
    #             head = head + f' and {queryString}'
    #     if query_parameters['dateFilter']['contentDate'] is not None or query_parameters['dateFilter']['publicationDate'] is not None:
    #         queryString = self._generateOdataDateFilter(query_parameters['dateFilter'])
    #         if not filter_already_started:
    #             queryString = f"&$filter={queryString}"
    #             filter_already_started = True
    #             head = head + queryString
    #         else:
    #             head = head + f' or {queryString}'
    #     if len(query_parameters['geoFilter']) != 0:
    #         queryString = f"{self._createGeoQueryString(query_parameters['geoFilter'])}"
    #         if not filter_already_started:
    #             queryString = f"&$filter={queryString}"
    #             head = head + queryString
    #         else:
    #             head = head + f' and {queryString}'
    #     if query_parameters['filter'] is not None and query_parameters['filter'] != '':
    #         head += f" and {query_parameters['filter']}"
    #     head += tail
    #     return head
    #
    # def _generateOdataDateFilter(self, dataFilter: dict):
    #     contentDateFilter = None
    #     publicationDateFilter = None
    #     filterString = str()
    #     if 'contentDate' in dataFilter and dataFilter['contentDate'] not in [None, ""]:
    #
    #         start_date = dataFilter['contentDate']['start']
    #         end_date = dataFilter['contentDate']['end']
    #         start_date_template = "ContentDate/Start ge {}T00:00:00.000Z"
    #         end_date_template = "ContentDate/End le {}T23:59:59.999Z"
    #         start_date_query = str()
    #         end_date_query = str()
    #         and_string = str()
    #
    #         if start_date is not None:
    #             start_date_query = start_date_template.format(dataFilter['contentDate']['start'])
    #         if end_date is not None:
    #             end_date_query = end_date_template.format(dataFilter['contentDate']['end'])
    #         if start_date is not None and end_date is not None:
    #             and_string = " and "
    #         contentDateFilter = start_date_query+and_string+end_date_query
    #     if 'publicationDate' in dataFilter and dataFilter['publicationDate'] not in [None, ""]:
    #
    #         start_date = dataFilter['publicationDate']['start']
    #         end_date = dataFilter['publicationDate']['end']
    #         start_date_template = "PublicationDate ge {}T00:00:00.000Z"
    #         end_date_template = "PublicationDate le {}T23:59:59.999Z"
    #         start_date_query = str()
    #         end_date_query = str()
    #         and_string = str()
    #
    #         if start_date is not None:
    #             start_date_query = start_date_template.format(dataFilter['publicationDate']['start'])
    #         if end_date is not None:
    #             end_date_query = end_date_template.format(dataFilter['publicationDate']['end'])
    #         if start_date is not None and end_date is not None:
    #             and_string = " and "
    #         publicationDateFilter = start_date_query + and_string + end_date_query
    #
    #     if contentDateFilter and publicationDateFilter:  # Case 1: str1 and str2 are populated
    #         filterString = f"({contentDateFilter} and {publicationDateFilter})"
    #     elif contentDateFilter and (
    #             not publicationDateFilter or publicationDateFilter.strip() == ""):  # Case 2: str1 is populated but str2 is empty or None
    #         filterString = f"{contentDateFilter}"
    #     elif publicationDateFilter and (
    #             not contentDateFilter or contentDateFilter.strip() == ""):  # Case 3: str2 is populated but str1 is empty or None
    #         filterString = f"{publicationDateFilter}"
    #     return filterString
    #
    # def _createMissionQueryStrings(self, mission: dict) -> Mission:
    #     missionQueryStrings = str()
    #     missionQueryStrings += f"Attributes/OData.CSC.StringAttribute/any(att:att/Name eq 'platformShortName' and att/OData.CSC.StringAttribute/Value eq '{mission['missionName']}')"
    #     for _mission in mission['attributes']:
    #         missionQueryStrings += f" and {ProductsInfoRetrieverAbstract._createAttributeSearchString(_mission)}"
    #     return Mission(mission['missionName'], missionQueryStrings)


class ACRIDownloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 'odata/v1/Products({})/$value'
        self._auth_on_redirect = True


class ACRIDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for ACRI datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "ACRI", "ACRI")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return ACRIIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = ACRIIdentificationServerConnector(self._name, self._identification_server)
        return ACRIProductInfoRetriever("ACRI", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = ACRIIdentificationServerConnector(self._name, self._identification_server)
        return ACRITotalCountRetriever("ACRI", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = ACRIIdentificationServerConnector(self._name, self._identification_server)
        return ACRIDownloader(self._dataSourceConfiguration, idServer)


"""

WERUM CONCRETE CLASSES

"""


class WERUMProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the S5P service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self.__filter_record = True
        self._url_tail = "odata/v1/Products?"

    def configure(self, filter_params: dict):
        self.__filter_record = True
        if len(filter_params['attributeFilter']) != 0 and filter_params['attributeFilter'][0]['flags']:
            tags = tags_to_dict(filter_params['attributeFilter'][0]['flags'])
            if 'report' in tags:
                if tags['report'].lower() == 'true':
                    self.__filter_record = False
        super().configure(filter_params)

    def _get_static_filter_string_pieces(self):
        if self.__filter_record:
            return "endswith(Name,%27zip%27) and "
        else:
            return ''

class WERUMTotalCountRetriever(BasicTotalCountRetriever):
    """
    Implementation of the BasicTotalCountRetriever for the S5P service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"


class WERUMDownloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 'odata/v1/Products({})/$value'
        self._auth_on_redirect = True


class WERUMDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for WERUM datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "WERUM", "WERUM")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return WERUMIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = WERUMIdentificationServerConnector(self._name, self._identification_server)
        return WERUMProductInfoRetriever("WERUM", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = WERUMIdentificationServerConnector(self._name, self._identification_server)
        return WERUMTotalCountRetriever("WERUM", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = WERUMIdentificationServerConnector(self._name, self._identification_server)
        return WERUMDownloader(self._dataSourceConfiguration, idServer)


"""

CLOUDFERRO CONCRETE CLASSES

"""


class CLOUDFERROProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the CLOUDFERRO service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"


class CLOUDFERROTotalCountRetriever(BasicTotalCountRetriever):
    """
    Implementation of the BasicTotalCountRetriever for the CLOUDFERRO service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"


class CLOUDFERRODownloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 'odata/v1/Products({})/$value'
        self._auth_on_redirect = True


class CLOUDFERRODataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for CLOUDFERRO datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "CLOUDFERRO", "CLOUDFERRO")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return CloudferroIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = CloudferroIdentificationServerConnector(self._name, self._identification_server)
        return CLOUDFERROProductInfoRetriever("CLOUDFERRO", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = CloudferroIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = CloudferroIdentificationServerConnector(self._name, self._identification_server)
        return CLOUDFERROTotalCountRetriever("CLOUDFERRO", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = CloudferroIdentificationServerConnector(self._name, self._identification_server)
        return CLOUDFERRODownloader(self._dataSourceConfiguration, idServer)


"""

LTA S5P CONCRETE CLASSES

"""


class LTAS5PProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the LTA S5P service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"

    def _post_process_url(self, url):
        # url = url.replace(" ", "%20")
        return url


class LTAS5PTotalCountRetriever(BasicTotalCountRetriever):
    """
    Implementation of the BasicTotalCountRetriever for the LTA S5P service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"


class LTAS5PDownloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 'odata/v1/Products({})/$value'
        self._auth_on_redirect = True

    def _get_token(self, session_id: str) -> str:
        access_token, expiration = CopsiConfiguration.ConfigurationHandler().get_access_token(session_id=session_id,
                                                                                              auth_server=self._id_server.name)
        if access_token is None:
            raise TokenDoesNotExist()
        return access_token


class LTAS5PDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for LTA S5P datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "LTA_S5P", "LTA_S5P")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return SimpleLTAS5PIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = SimpleLTAS5PIdentificationServerConnector(self._name, self._identification_server)
        return LTAS5PProductInfoRetriever("LTA_S5P", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = SimpleLTAS5PIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = SimpleLTAS5PIdentificationServerConnector(self._name, self._identification_server)
        return LTAS5PTotalCountRetriever("LTA_S5P", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = SimpleLTAS5PIdentificationServerConnector(self._name, self._identification_server)
        return LTAS5PDownloader(self._dataSourceConfiguration, idServer)


"""

EXPRIVIA S1 CONCRETE CLASSES

"""


class EXPRIVIAS1ProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the EXPRIVIA S1 service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "s1/odata/v1/Products?"


class EXPRIVIAS1TotalCountRetriever(BasicTotalCountRetriever):
    """
    Implementation of the BasicTotalCountRetriever for the EXPRIVIA S1 service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "s1/odata/v1/Products?"


class EXPRIVIAS1Downloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 's1/odata/v1/Products({})/$value'
        self._auth_on_redirect = True


class EXPRIVIAS1DataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for EXPRIVIA S1 datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "EXPRIVIA_S1", "EXPRIVIA_S1")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return EXPRIVIAS1IdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = EXPRIVIAS1IdentificationServerConnector(self._name, self._identification_server)
        return EXPRIVIAS1ProductInfoRetriever("EXPRIVIA_S1", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = EXPRIVIAS1IdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = EXPRIVIAS1IdentificationServerConnector(self._name, self._identification_server)
        return EXPRIVIAS1TotalCountRetriever("EXPRIVIA_S1", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = EXPRIVIAS1IdentificationServerConnector(self._name, self._identification_server)
        return EXPRIVIAS1Downloader(self._dataSourceConfiguration, idServer)


"""

EXPRIVIA S3 CONCRETE CLASSES

"""


class EXPRIVIAS3ProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the EXPRIVIA S3 service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "s3/odata/v1/Products?"


class EXPRIVIAS3TotalCountRetriever(BasicTotalCountRetriever):
    """
    Implementation of the BasicTotalCountRetriever for the EXPRIVIA S3 service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "s3/odata/v1/Products?"


class EXPRIVIAS3Downloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 's3/odata/v1/Products({})/$value'
        self._auth_on_redirect = True


class EXPRIVIAS3DataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for EXPRIVIA S3 datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "EXPRIVIA_S3", "EXPRIVIA_S3")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return EXPRIVIAS3IdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = EXPRIVIAS3IdentificationServerConnector(self._name, self._identification_server)
        return EXPRIVIAS3ProductInfoRetriever("EXPRIVIA_S3", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = EXPRIVIAS3IdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = EXPRIVIAS3IdentificationServerConnector(self._name, self._identification_server)
        return EXPRIVIAS3TotalCountRetriever("EXPRIVIA_S3", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = EXPRIVIAS3IdentificationServerConnector(self._name, self._identification_server)
        return EXPRIVIAS3Downloader(self._dataSourceConfiguration, idServer)


"""

EXPRIVIA S2 CONCRETE CLASSES

"""


class EXPRIVIAS2ProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the EXPRIVIA S2 service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "s2/odata/v1/Products?"


class EXPRIVIAS2TotalCountRetriever(BasicTotalCountRetriever):
    """
    Implementation of the BasicTotalCountRetriever for the EXPRIVIA S2 service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "s2/odata/v1/Products?"


class EXPRIVIAS2Downloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 's2/odata/v1/Products({})/$value'
        self._auth_on_redirect = True


class EXPRIVIAS2DataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for EXPRIVIA S2 datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "EXPRIVIA_S2", "EXPRIVIA_S2")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return EXPRIVIAS2IdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = EXPRIVIAS2IdentificationServerConnector(self._name, self._identification_server)
        return EXPRIVIAS2ProductInfoRetriever("EXPRIVIA_S2", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = EXPRIVIAS2IdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = EXPRIVIAS2IdentificationServerConnector(self._name, self._identification_server)
        return EXPRIVIAS2TotalCountRetriever("EXPRIVIA_S2", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = EXPRIVIAS2IdentificationServerConnector(self._name, self._identification_server)
        return EXPRIVIAS2Downloader(self._dataSourceConfiguration, idServer)


"""

STAC BASE CLASSES

"""


class STACProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the STAC protocol
    """

    def __init__(self, name: str, data_source: dict, url_tail: str):
        super().__init__(name, data_source)
        # self.__collection = "eup_products"
        self._url_tail = url_tail

    def _merge_results(self, results: list) -> dict:

        values = dict()
        values['type'] = 'FeatureCollection'
        values['numberMatched'] = 0
        values['numberReturned'] = 0
        values['features'] = list()
        for result in results:
            values['numberMatched'] += result['numberMatched']
            values['numberReturned'] += result['numberReturned']
            values['features'] += result['features']

        return values

    def _create_filter_string(self, query_parameters: dict) -> str:
        """
        This creates the mission filter string from the params.
        :param query_parameters: A dictionary containing the query parameters
        :return: string containing the query
        """
        filter_already_started = False

        tail = str()
        head = str()

        static_filter_string_pieces = self._get_static_filter_string_pieces()
        configured_allowed_missions = CopsiConfiguration.ConfigurationHandler().get_allowed_missions(
            self._retriever_name)
        if len(query_parameters['attributeFilter']) != 0:
            allowed_missions = [m for m in query_parameters['attributeFilter'] if
                                m['missionName'] in configured_allowed_missions]
        else:
            allowed_missions = self._create_sentinel_request_body_parts(configured_allowed_missions)
        if len(allowed_missions) == 0:
            return str()
        for index, mission in enumerate(allowed_missions):
            queryString = self._createMissionQueryStrings(mission).queryString
            if not filter_already_started:
                if len(allowed_missions) > 1:
                    queryString = f"{static_filter_string_pieces}({queryString}"
                else:
                    queryString = f"{static_filter_string_pieces}{queryString}"
                filter_already_started = True
                head = head + queryString
            else:
                head = head + f' or {queryString}'
            if index == len(allowed_missions) - 1 and len(allowed_missions) > 1:
                head = head + ")"
        if query_parameters['dateFilter']['contentDate'] is not None or \
                query_parameters['dateFilter'][
                    'publicationDate'] is not None:
            queryString = self._generateDateFilter(query_parameters['dateFilter'])
            if not filter_already_started:
                queryString = f"{static_filter_string_pieces}{queryString}"
                filter_already_started = True
                head = head + queryString
            else:
                head = head + f' and {queryString}'
        if len(query_parameters['geoFilter']) != 0:
            queryString = f"{self._createGeoQueryString(query_parameters['geoFilter'])}"
            if not filter_already_started:
                queryString = f"{static_filter_string_pieces}{queryString}"
                head = head + queryString
            else:
                head = head + f' and {queryString}'
        if query_parameters['name'] is not None and query_parameters['name'] != '':

            stac_query = pattern_to_query(query_parameters['name'], convert_single_pattern_to_stac)

            stac_query = f' and ({stac_query})'
            head += stac_query

        head += tail
        head = self._filter_string_post_process(head)
        return head

    def _createMissionQueryStrings(self, mission: dict) -> Mission:
        """
        Creates a mission odata query string containing th name of the mission and the associated search attributes
        :param mission: Dictionary containing the mission search parameters
        :return: the Odata search string
        """
        missionQueryStrings = "("
        missionQueryStrings += f"properties.constellation = '{mission['missionName'].lower()}'"
        for _mission in mission['attributes']:
            missionQueryStrings += f" and {self._createAttributeSearchString(_mission)}"
        missionQueryStrings += ')'
        return Mission(mission['missionName'], missionQueryStrings)

    def _attributes_map(self, attribute: dict) -> dict:
        _attribute_copy = attribute.copy()
        if _attribute_copy['name'] == 'productType':
            _attribute_copy['name'] = 'properties.s2:product_type'
        if _attribute_copy['name'] == 'cloudCover':
            _attribute_copy['name'] = 'properties.eo:cloud_cover'
        if _attribute_copy['name'] == 'relativeOrbitNumber':
            _attribute_copy['name'] = 'properties.sat:relative_orbit'
        if _attribute_copy['name'] == 'orbitNumber':
            _attribute_copy['name'] = 'properties.sat:absolute_orbit'
        if _attribute_copy['name'] == 'operationalMode':
            _attribute_copy['name'] = 'properties.sentinel:mode'
        if _attribute_copy['name'] == 'timeliness':
            _attribute_copy['name'] = 'properties.sentinel:timeliness'
        if _attribute_copy['name'] == 'id':
            _attribute_copy['name'] = 'properties.sentinel:id'
        if _attribute_copy['name'] == 'duration':
            _attribute_copy['name'] = 'properties.duration'
        if _attribute_copy['name'] == 'order':
            _attribute_copy['name'] = 'properties.sentinel:order'
        return _attribute_copy

    def _createAttributeSearchString(self, _attribute: dict) -> str:
        """
        Creates an Odata search string starting from a search parameter dictionary
        :param _attribute: The search parameter dictionary
        :return: The odata string
        :raises UnknownParameterType: if the parameter type is not known
        """
        _attribute_copy = self._attributes_map(_attribute)

        attribute_type = _attribute_copy['valueType']
        logger.debug(f"Attribute type: {attribute_type}")

        if attribute_type == 'string':
            return self._getStringQueryString(_attribute_copy['name'], _attribute_copy['value'])
        if attribute_type == 'substring':
            return self._getSubstringQueryString(_attribute_copy['name'], _attribute_copy['value'])
        elif attribute_type == 'integer':
            return self._getIntegerQueryString(_attribute_copy['name'], _attribute_copy['value'])
        elif attribute_type == 'array':
            return self._getArrayQueryString(_attribute_copy['name'], _attribute_copy['value'])
        elif attribute_type == 'range':
            return self._getNumericIntervalQueryString(_attribute_copy['name'],
                                                       _attribute_copy['value'][0],
                                                       _attribute_copy['value'][1])
        else:
            raise UnknownParameterType(attribute_type)

    def _getStringQueryString(self, field_name: str, value: str) -> str:
        """
        Creates an Odata string of a string search attribute
        :param field_name: The name of the attribute
        :param value: The value of the attribute
        :return: The odata string
        """
        search_string = f"{field_name} = '{value}'"
        return search_string

    def _getSubstringQueryString(self, field_name: str, value: str) -> str:
        """
        Creates an Odata string of a string search attribute
        :param field_name: The name of the attribute
        :param value: The value of the attribute
        :return: The odata string
        """
        search_string = f"{field_name} LIKE '%{value}%'"
        return search_string

    def _getIntegerQueryString(self, field_name: str, value: int):
        """
        Creates an Odata string of an integer search attribute
        :param field_name: The name of the attribute
        :param value: The value of the attribute
        :return: The odata string
        """
        search_string = f"{field_name} = {value}"
        return search_string

    def _getArrayQueryString(self, field_name: str, values: tuple):
        """
        Creates an Odata string of an array search attribute
        :param field_name: The name of the attribute
        :param values: The values of the attribute
        :return: The odata string
        """
        total_search_string = str()
        search_string = "({} = '{}')"
        for index, value in enumerate(values):
            if field_name == 'platformSerialIdentifier':  # Comportamento specifico per poter fare ricerche utilizzzando
                # solo il serial identifier
                partial_search_string = f"(properties.platform LIKE '%{value.lower()}')"
            else:
                partial_search_string = search_string.format(field_name, value)
            if index != len(values) - 1:
                partial_search_string += ' or '
            total_search_string += partial_search_string
        total_search_string = '(' + total_search_string + ')'
        return total_search_string

    def _getNumericIntervalQueryString(self, field_name: str, start: int, end: int):
        """
        Creates an Odata string of a numeric interval search attribute
        :param field_name: The name of the attribute
        :param start: The left end of the range
        :param end: The right end of the range
        :return: The odata string
        """
        search_string = f"{field_name} >= {start} and {field_name} <= {end}"
        return search_string

    def _generateDateFilter(self, dataFilter: dict):
        """
        Generate an Odata date search string.
        It operates differently between contentDate and publicationDate because the first one is a range and the former is a date.
        The contentDate search will look for date ranges than intersects with the requested one
        The publicationDate search will look for dates in the requested range
        :param dataFilter: Date dictionary containing the date range.
        :return:
        """
        contentDateFilter = None
        publicationDateFilter = None
        filterString = str()
        if 'contentDate' in dataFilter and dataFilter['contentDate'] not in [None, ""]:
            start_date = dataFilter['contentDate']['start']
            end_date = dataFilter['contentDate']['end']

            if None not in (start_date, end_date):
                start_date_template = "(properties.start_datetime >= '{}' and properties.start_datetime <= '{}')"
                end_date_template = "(properties.end_datetime >= '{}' and properties.end_datetime <= '{}')"
                both_date_template = "(properties.start_datetime <= '{}' and properties.end_datetime >= '{}')"
                both_date_query = both_date_template.format(start_date, end_date)
                start_date_query = start_date_template.format(dataFilter['contentDate']['start'],
                                                              dataFilter['contentDate']['end'])
                end_date_query = end_date_template.format(dataFilter['contentDate']['start'],
                                                          dataFilter['contentDate']['end'])
                contentDateFilter = f"({both_date_query} or {start_date_query} or {end_date_query})"
            elif start_date is not None:
                contentDateFilter = f"(properties.start_datetime >= '{start_date}')"
            else:
                contentDateFilter = f"(properties.end_datetime <= '{end_date}')"

        if 'publicationDate' in dataFilter and dataFilter['publicationDate'] not in [None, ""]:
            start_date = dataFilter['publicationDate']['start']
            end_date = dataFilter['publicationDate']['end']

            if start_date is not None and self._is_time_present(start_date):
                start_date_template = "properties.published >= '{}'"
            else:
                start_date_template = "properties.published >= '{}T00:00:00.000Z'"
            if end_date is not None and self._is_time_present(end_date):
                end_date_template = "properties.published <= '{}'"
            else:
                end_date_template = "properties.published <= '{}T23:59:59.999Z'"
            start_date_query = str()
            end_date_query = str()
            or_string = str()
            if start_date is not None:
                start_date_query = start_date_template.format(dataFilter['publicationDate']['start'])
            if end_date is not None:
                end_date_query = end_date_template.format(dataFilter['publicationDate']['end'])
            if start_date is not None and end_date is not None:
                or_string = " and "
            publicationDateFilter = start_date_query + or_string + end_date_query

        if contentDateFilter and publicationDateFilter:  # Case 1: str1 and str2 are populated
            filterString = f"(({contentDateFilter}) and {publicationDateFilter})"
        elif contentDateFilter and (
                not publicationDateFilter or publicationDateFilter.strip() == ""):  # Case 2: str1 is populated but str2 is empty or None
            filterString = f"({contentDateFilter})"
        elif publicationDateFilter and (
                not contentDateFilter or contentDateFilter.strip() == ""):  # Case 3: str2 is populated but str1 is empty or None
            filterString = f"({publicationDateFilter})"
        return filterString

    def _createGeoQueryString(self, multipolygon: list):
        coordinatesString = str()
        for index3, polygon_composition in enumerate(multipolygon):
            if index3 == 0:
                coordinatesString += '('
            for index4, polygon in enumerate(polygon_composition):
                if index4 == 0:
                    coordinatesString += '('
                for index2, coordinateCouple in enumerate(polygon):
                    if index2 == 0:
                        coordinatesString += '('
                    coordinatesString += f"{coordinateCouple[0]} {coordinateCouple[1]}"
                    if index2 != len(polygon) - 1:
                        coordinatesString += ','
                    else:
                        coordinatesString += ')'
                if index4 == len(polygon_composition) - 1:
                    coordinatesString += ')'
            if index3 == len(multipolygon) - 1:
                coordinatesString += ')'
            else:
                coordinatesString += ','
        toReturn = f"S_INTERSECTS(geometry, MULTIPOLYGON{coordinatesString})"
        return toReturn

    def _get_desired_properties(self):
        return ['properties']

    def _alter_filter_parameters(self, filter_parameters: dict) -> dict:
        modified_query_parameters = filter_parameters.copy()
        if modified_query_parameters['order'] == 'PublicationDate':
            modified_query_parameters['order'] = 'properties.published'
        if modified_query_parameters['order'] == 'ContentDate':
            modified_query_parameters['order'] = 'properties.start_datetime'
        return modified_query_parameters

    def _process(self):
        """
        Start the task that asks the datasource for a search.
        It populates the internal response variable when done
        :return:
        """
        try:
            if self._filter_parameters is None:
                raise ValueError("Search parameters not set")
            filter_parameters = self._alter_filter_parameters(self._filter_parameters)
            response = str()
            error_code = 0
            if 'top' in filter_parameters:
                total_top = filter_parameters['top']
            else:
                total_top = sys.maxsize
            filter_parameters['top'] = total_top
            total_top -= filter_parameters['top']

            filter_string = self._create_filter_string(filter_parameters)
            # logger.debug(f"FILTER STRING:\n{filter_string}")
            filters = parse(filter_string)
            cql2_string = to_cql2(filters)
            stac_api_search_dictionary = dict()
            stac_api_search_dictionary['filter'] = json.loads(cql2_string)
            stac_api_search_dictionary['collections'] = [self._data_source['collection']]
            stac_api_search_dictionary['fields'] = {'include': self._get_desired_properties()}
            logger.debug(f"SEARCH JSON BEFORE DATE CONVERTION: {stac_api_search_dictionary}")
            stac_api_search_dictionary['filter'] = modifyDateSearchValues(stac_api_search_dictionary['filter'])
            stac_api_search_dictionary['limit'] = filter_parameters['top']

            order_dict = dict()
            order_dict['field'] = filter_parameters['order']
            order_dict['direction'] = filter_parameters['sort']
            stac_api_search_dictionary['sortby'] = [order_dict]

            # logger.debug(f"FINAL SEARCH JSON : {stac_api_search_dictionary}")
            cql2_string = json.dumps(stac_api_search_dictionary)

            if len(filter_string) == 0:
                error_code = 0
                response = self._create_empty_response()
            else:
                try:
                    response = self._call_for_search_post(cql2_string)
                except DataSourceError as err:
                    error_code = -1
                    response = str(err)
                    logger.error(err)
                except AuthenticationError as err:
                    error_code = -2
                    response = str(err)
                    logger.error(err)
                except ClientTimeoutException as err:
                    error_code = -3
                    response = "Client timeout"
                except Exception as err:
                    error_code = -4
                    _, err, _ = sys.exc_info()
                    logger.error(f"Generic error: {str(err)} : {traceback.format_tb(err.__traceback__)}")
                    response = "Generic error"
                else:
                    error_code = 0
                    response = self._elaborate_response(response)
                    # logger.debug(f"RESPONSE FROM CATALOG: {response}")
            self.response.error_code = error_code
            self.response.response = response
            self.request = cql2_string
            self.protocol = 'STAC'
        except InvalidNameSearchPattern as err:
            self.response.error_code = -6
            self.response.response = str(err)
        except PoolError as err:
            self.response.error_code = -5
            self.response.response = f"Connection release error: {err}"
        except Exception as ex:
            logger.error(str(ex), exc_info=True)
            self.response.error_code = -100
            self.response.response = "Generic error"

    def _call_for_search_post(self, data: str) -> dict:
        """
        Method to call to start a search
        :return: A dictionary containing the response
        """
        credentials = None
        if 'username' in self._data_source:
            credentials = (self._data_source["username"], self._data_source["password"])
        call_url = f"{self._data_source['protocol']}://{self._data_source['hostname']}:{self._data_source['tcp_port']}/{self._url_tail}"
        logger.debug(call_url)
        response = self._call_search_api_post(url=call_url, timeout=self._timeout, data=data, credentials=credentials)
        return response

    def _call_search_api_post(self, url, data: str, credentials: tuple = None, timeout=None):
        """
        Calls the datasource search api
        :param url: The url of the datasource
        :return:
        """
        response = None
        try:
            response = requests.post(url=url,
                                     auth=credentials,
                                     verify=False,
                                     timeout=timeout,
                                     data=data)
        except requests.ConnectionError as e:
            logger.error(f"Connection refused: {str(e)}")
            raise DataSourceError("Connection refused")
        except requests.exceptions.ReadTimeout as e:
            logger.error(f"Client timeout: {str(e)}")
            raise ClientTimeoutException()
        finally:
            if response is not None:
                actual_url = response.history[0].url if response.history else response.url
                # logger.debug(f"ACTUAL URL: {actual_url}")
                actual_headers = response.request.headers
                # logger.debug(f"ACTUAL HEADERS {actual_headers}")
                debug_curl_command = f'CURL FOR TESTING:\ncurl "{actual_url}"'
                for k, v in actual_headers.items():
                    debug_curl_command += f' --header "{k}: {v}"'
                body = response.request.body
                debug_curl_command += f' --data {body}"'
                logger.debug(f'CURL FOR TESTING:\n{debug_curl_command}')
        if response.status_code != 200:
            logger.error(f"Http error while calling datasource: {response.status_code}")
            raise DataSourceError(f"Http error: {response.status_code}")
        # The following is to address that sometimes the DataSource server returns a page with 404 error message, but the http error is 200
        if 'text/html' in response.headers.get('Content-Type', ''):
            logger.error(f"Error retrieving data from datasource: html page got.")
            raise DataSourceError(f"Error retrieving data from datasource: html page got.")
        return response.json()


class STACDownloader(ProductDownloader):
    def __init__(self, url: dict):
        ProductDownloader.__init__(self, url)
        self._url_tail = 'get_product?'
        self._auth_on_redirect = False

    def _get(self, url: str, headers: dict | None) -> bytes:
        """
        Download a product from a datasource
        :param url: The url of the download service
        :param headers: The http headers
        :return: A buffer containing the product
        """
        logger.debug(f"URL inviata: {url}")
        storage = S3Storage()
        key = storage.get_index_from_href(url)
        yield from storage.load_product(key)

    def downloader(self, _id: str, session_id: str = None, credentials: DownloadCredentials = None):
        """
        Generator to return the product in bytes chunks
        :param _id: The id of the product to download
        :return: The buffer chink
        """
        logger.debug(f"Start downloading of {id}")
        yield from self._get(_id, None)


"""

EUP NEW CATALOG CONCRETE CLASSES

"""


class EupCatalog2ProductInfoRetriever(STACProductInfoRetriever):
    def __init__(self, name: str, data_source: dict):
        super().__init__(name, data_source, 'search?')


class EupCatalog2Downloader(STACDownloader):
    pass


class EupCatalog2DataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for the new EUP catalog datasource
    """

    def __init__(self, name: str):
        DataSourceConnectorAbstractFactory.__init__(self, name, "EupCatalog2", "EupCatalog2")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector | None:
        return None

    def getProductInfoRetriever(self):
        return EupCatalog2ProductInfoRetriever("EupCatalog2", self._dataSourceConfiguration)

    def getQuickViewRetriever(self):
        return MockQuickViewRetriever(self._dataSourceConfiguration)

    def getTotalCountRetriever(self):
        return MockTotalCountRetriever("EupCatalog2", self._dataSourceConfiguration)

    def getProductDownloader(self):
        return EupCatalog2Downloader(self._dataSourceConfiguration)


"""

MISSION PLANNING CONCRETE CLASSES

"""


class MissionPlanningProductInfoRetriever(STACProductInfoRetriever):
    def __init__(self, name: str, data_source: dict):
        super().__init__(name, data_source, "mp-stac-api/search?")

    def _get_desired_properties(self):
        return ['properties', 'geometry', 'type', 'id', 'bbox', 'stac_version', 'assets', 'collection']

class MissionPlanningDownloader(STACDownloader):

    def downloader(self, _id: str, session_id: str = None, credentials: DownloadCredentials = None):
        raise DatasourceHasNoDownloadableProductsException()
        yield b''


class MissionPlanningDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for the new EUP catalog datasource
    """

    def __init__(self, name: str):
        DataSourceConnectorAbstractFactory.__init__(self, name, "MissionPlanning", "MissionPlanning")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector | None:
        return None

    def getProductInfoRetriever(self):
        return MissionPlanningProductInfoRetriever("MissionPlanning", self._dataSourceConfiguration)

    def getQuickViewRetriever(self):
        return MockQuickViewRetriever(self._dataSourceConfiguration)

    def getTotalCountRetriever(self):
        return MockTotalCountRetriever("MissionPlanning", self._dataSourceConfiguration)

    def getProductDownloader(self):
        return MissionPlanningDownloader(self._dataSourceConfiguration)


"""

WERUM S1C REF CONCRETE CLASSES

"""


class S1CWERUMREFProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the S5P service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"
        self.__filter_record = True

    def configure(self, filter_params: dict):
        if len(filter_params['attributeFilter']) != 0 and filter_params['attributeFilter'][0]['flags']:
            tags = tags_to_dict(filter_params['attributeFilter'][0]['flags'])
            if 'report' in tags:
                if tags['report'].lower() == 'true':
                    self.__filter_record = False
        super().configure(filter_params)

    def _get_static_filter_string_pieces(self):
        if self.__filter_record:
            return "endswith(Name,%27zip%27) and "
        else:
            return ''

class S1CWERUMREFTotalCountRetriever(BasicTotalCountRetriever):
    """
    Implementation of the BasicTotalCountRetriever for the S5P service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"


class S1CWERUMREFDownloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 'odata/v1/Products({})/$value'
        self._auth_on_redirect = True


class S1CWERUMREFDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for WERUM datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "S1C WERUM REF", "S1C WERUM REF")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return S1CWERUMREFIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = S1CWERUMREFIdentificationServerConnector(self._name, self._identification_server)
        return S1CWERUMREFProductInfoRetriever("S1C WERUM REF", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = S1CWERUMREFIdentificationServerConnector(self._name, self._identification_server)
        return S1CWERUMREFTotalCountRetriever("S1C WERUM REF", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = S1CWERUMREFIdentificationServerConnector(self._name, self._identification_server)
        return S1CWERUMREFDownloader(self._dataSourceConfiguration, idServer)


"""

WERUM S1C CONCRETE CLASSES

"""


class S1CWERUMOPEProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the WERUM PRIP service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"
        self.__filter_record = True

    def configure(self, filter_params: dict):
        if len(filter_params['attributeFilter']) != 0 and filter_params['attributeFilter'][0]['flags']:
            tags = tags_to_dict(filter_params['attributeFilter'][0]['flags'])
            if 'report' in tags:
                if tags['report'].lower() == 'true':
                    self.__filter_record = False
        super().configure(filter_params)

    def _get_static_filter_string_pieces(self):
        if self.__filter_record:
            return "endswith(Name,%27zip%27) and "
        else:
            return ''

class S1CWERUMOPETotalCountRetriever(BasicTotalCountRetriever):
    """
    Implementation of the BasicTotalCountRetriever for the S5P service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"


class S1CWERUMOPEDownloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 'odata/v1/Products({})/$value'
        self._auth_on_redirect = True


class S1CWERUMOPEDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for WERUM datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "S1C WERUM", "S1C WERUM")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return S1CWERUMOPEIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = S1CWERUMOPEIdentificationServerConnector(self._name, self._identification_server)
        return S1CWERUMREFProductInfoRetriever("S1C WERUM", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = S1CWERUMOPEIdentificationServerConnector(self._name, self._identification_server)
        return S1CWERUMOPETotalCountRetriever("S1C WERUM", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = S1CWERUMOPEIdentificationServerConnector(self._name, self._identification_server)
        return S1CWERUMOPEDownloader(self._dataSourceConfiguration, idServer)


"""

S1C SERCO CONCRETE CLASSES

"""


class S1CSercoProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the S3B service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"

    def _create_filter_string(self, query_parameters: dict):
        """
        This creates the mission filter string from the params.
        In this instance it will also replace the ' character with %27
        :param query_parameters: A dictionary containing the query parameters
        :return: string containing the query
        """
        query_string = super()._create_filter_string(query_parameters)
        query_string = query_string.replace("'", "%27")
        return query_string

    def _get_static_filter_string_pieces(self):
        return "endswith(Name,%27zip%27) and "


class S1CSercoTotalCountRetriever(BasicTotalCountRetriever):
    """
    Implementation of the BasicTotalCountRetriever for the S3B service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "e2e/odata/v1/Products?"

    def _create_filter_string(self, query_parameters: dict):
        """
        This creates the mission filter string from the params.
        In this instance it will also replace the ' character with %27
        :param query_parameters: A dictionary containing the query parameters
        :return: string containing the query
        """
        query_string = super()._create_filter_string(query_parameters)
        query_string = query_string.replace("'", "%27")
        return query_string


class S1CSercoDownloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 'odata/v1/Products({})/$value'


class S1CSercoDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for S1C SERCO datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "S1C SERCO", "S1C SERCO")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return S1CSercoIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = S1CSercoIdentificationServerConnector(self._name, self._identification_server)
        return S1CSercoProductInfoRetriever("S1C SERCO", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = S1CSercoIdentificationServerConnector(self._name, self._identification_server)
        return S1CSercoTotalCountRetriever("S1C SERCO", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = S1CSercoIdentificationServerConnector(self._name, self._identification_server)
        return S1CSercoDownloader(self._dataSourceConfiguration, idServer)


"""

S3B TELESPAZIO CONCRETE CLASSES

"""


class S3BTPZProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the S3B service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "prip/odata/v1/Products?"

    def _create_filter_string(self, query_parameters: dict):
        """
        This creates the mission filter string from the params.
        In this instance it will also replace the ' character with %27
        :param query_parameters: A dictionary containing the query parameters
        :return: string containing the query
        """
        query_string = super()._create_filter_string(query_parameters)
        logger.debug(f"Querystring iniziale: {query_string}")
        query_string = query_string.replace("'", "%27")
        logger.debug(f'Querystring dopo {query_string}')
        return query_string


class S3BTPZTotalCountRetriever(BasicTotalCountRetriever):
    """
    Implementation of the BasicTotalCountRetriever for the S3B service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"

    def _create_filter_string(self, query_parameters: dict):
        """
        This creates the mission filter string from the params.
        In this instance it will also replace the ' character with %27
        :param query_parameters: A dictionary containing the query parameters
        :return: string containing the query
        """
        query_string = super()._create_filter_string(query_parameters)
        query_string = query_string.replace("'", "%27")
        query_string = query_string.replace("$", "%24")
        return query_string


class S3BTPZDownloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 'odata/v1/Products({})/$value'


class S3BTPZDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for S3A datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "S3B TPZ OPE", "S3B TPZ OPE")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return S3BTPZIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = S3BTPZIdentificationServerConnector(self._name, self._identification_server)
        return S3BTPZProductInfoRetriever("S3B TPZ OPE", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = S3BTPZIdentificationServerConnector(self._name, self._identification_server)
        return S3BTPZTotalCountRetriever("S3B TPZ OPE", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = S3BTPZIdentificationServerConnector(self._name, self._identification_server)
        return S3BTPZDownloader(self._dataSourceConfiguration, idServer)


"""

AUXIP CONCRETE CLASSES

"""
class AuxipProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the Auxip service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"


class AuxipTotalCountRetriever(BasicTotalCountRetriever):
    """
    Implementation of the BasicTotalCountRetriever for the Auxip service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "/odata/v1/Products?"


class AuxipDownloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 'odata/v1/Products({})/$value'
        self._auth_on_redirect = True


class AuxipDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for Auxip datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "AUXIP", "AUXIP")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return AuxipIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = AuxipIdentificationServerConnector(self._name, self._identification_server)
        return AuxipProductInfoRetriever("AUXIP", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = AuxipIdentificationServerConnector(self._name, self._identification_server)
        return AuxipTotalCountRetriever("AUXIP", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = AuxipIdentificationServerConnector(self._name, self._identification_server)
        return AuxipDownloader(self._dataSourceConfiguration, idServer)


"""

REPRO CONCRETE CLASSES

"""
class ReproProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the Repro service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"

class ReproTotalCountRetriever(BasicTotalCountRetriever):
    """
    Implementation of the BasicTotalCountRetriever for the Repro service
    """

    def __init__(self, name: str, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "/odata/v1/Products?"


class ReproDownloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 'odata/v1/Products({})/$value'


class ReproDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for Repro datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "REPRO", "REPRO")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return ReproIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = ReproIdentificationServerConnector(self._name, self._identification_server)
        return ReproProductInfoRetriever("REPRO", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = MockIdentificationServerConnector(self._name, self._identification_server)
        return MockQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = ReproIdentificationServerConnector(self._name, self._identification_server)
        return ReproTotalCountRetriever("REPRO", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = ReproIdentificationServerConnector(self._name, self._identification_server)
        return ReproDownloader(self._dataSourceConfiguration, idServer)


"""

S1D CONCRETE CLASSES

"""


class S1DProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the S1D service
    """

    def __init__(self,name: str,data_source: dict,id_server: IdentificationServerConnector):
        super().__init__(name,data_source,id_server)
        self.__filter_record = True
        self._url_tail = "odata/v1/Products?"

    def configure(self,filter_params: dict):
        self.__filter_record = True

        if len(filter_params['attributeFilter']) != 0 and filter_params['attributeFilter'][0]['flags']:
            tags = tags_to_dict(filter_params['attributeFilter'][0]['flags'])
            if 'report' in tags:
                if tags['report'].lower() == 'true':
                    self.__filter_record = False
        super().configure(filter_params)

    def _get_static_filter_string_pieces(self):
        if self.__filter_record:
            return "endswith(Name,%27zip%27) and "
        else:
            return ''

    def _create_filter_string(self,query_parameters: dict):
        """
        This creates the mission filter string from the params.
        In this instance it will also replace the ' character with %27
        :param query_parameters: A dictionary containing the query parameters
        :return: string containing the query
        """
        query_string = super()._create_filter_string(query_parameters)
        query_string = query_string.replace("'","%27")
        return query_string


class S1DTotalCountRetriever(BasicTotalCountRetriever):
    """
    Implementation of the BasicTotalCountRetriever for the S1D service
    """

    def __init__(self, name, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "odata/v1/Products?"

    def _post_process_url(self, url):
        # url = url.replace("$", "%24")
        return url


class S1DQuickViewRetriever(QuickViewRetriever):
    def run(self):
        if self.product_id is None:
            raise ValueError("Product id not set")
        call_url = f"https://{self.data_source['hostname']}/odata/v1/Assets({self.product_id})/$value"
        token = self._id_server.getAccessToken()
        self.response = self._call_for_QL(call_url, token)


class S1DDownloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 'odata/v1/Products({})/$value'
        self._auth_on_redirect = True


class S1DDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for S1D datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "S1D GSS", "S1D GSS")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return S1DIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = S1DIdentificationServerConnector(self._name, self._identification_server)
        return S1DProductInfoRetriever("S1D GSS", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = S1DIdentificationServerConnector(self._name, self._identification_server)
        return S1DQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = S1DIdentificationServerConnector(self._name, self._identification_server)
        return S1DTotalCountRetriever("S1D GSS", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = S1DIdentificationServerConnector(self._name, self._identification_server)
        return S1DDownloader(self._dataSourceConfiguration, idServer)


"""

GSS CONCRETE CLASSES

"""


class GSSProductInfoRetriever(BasicProductInfoRetriever):
    """
    Implementation of the BasicProductInfoRetriever for the GSS service
    """

    def __init__(self,name: str,data_source: dict,id_server: IdentificationServerConnector):
        super().__init__(name,data_source,id_server)
        self.__filter_record = True
        self._url_tail = "gss-cat-02/odata/v2/Products?"

    def configure(self,filter_params: dict):
        self.__filter_record = True

        if len(filter_params['attributeFilter']) != 0 and filter_params['attributeFilter'][0]['flags']:
            tags = tags_to_dict(filter_params['attributeFilter'][0]['flags'])
            if 'report' in tags:
                if tags['report'].lower() == 'true':
                    self.__filter_record = False
        super().configure(filter_params)

    def _get_static_filter_string_pieces(self):
        if self.__filter_record:
            return "endswith(Name,%27zip%27) and "
        else:
            return ''

    def _create_filter_string(self,query_parameters: dict):
        """
        This creates the mission filter string from the params.
        In this instance it will also replace the ' character with %27
        :param query_parameters: A dictionary containing the query parameters
        :return: string containing the query
        """
        query_string = super()._create_filter_string(query_parameters)
        query_string = query_string.replace("'","%27")
        return query_string


class GSSTotalCountRetriever(BasicTotalCountRetriever):
    """
    Implementation of the BasicTotalCountRetriever for the GSS service
    """

    def __init__(self, name, data_source: dict, id_server: IdentificationServerConnector):
        super().__init__(name, data_source, id_server)
        self._url_tail = "gss-cat-02/odata/v2/Products"

    def _post_process_url(self, url):
        # url = url.replace("$", "%24")
        return url


class GSSQuickViewRetriever(QuickViewRetriever):
    def run(self):
        if self.product_id is None:
            raise ValueError("Product id not set")
        call_url = f"https://{self.data_source['hostname']}/odata/v1/Assets({self.product_id})/$value"
        token = self._id_server.getAccessToken()
        self.response = self._call_for_QL(call_url, token)


class GSSDownloader(ProductDownloader):
    def __init__(self, url: dict, id_server: IdentificationServerConnector):
        ProductDownloader.__init__(self, url, id_server)
        self._url_tail = 'gss-cat-02/odata/v2/Products({})/$value'
        self._auth_on_redirect = True


class GSSDataSourceConnectorFactory(DataSourceConnectorAbstractFactory):
    """
    Concrete factory for DataSourceConnectorAbstractFactory for S1D datasource
    """

    def __init__(self, name: str):
        """
        Constructor
        :param name: Id of the factory
        """
        DataSourceConnectorAbstractFactory.__init__(self, name, "GSS", "GSS")

    def getAuthenticationServerConnector(self) -> IdentificationServerConnector:
        return GSSIdentificationServerConnector(self._name, self._identification_server)

    def getProductInfoRetriever(self):
        idServer = GSSIdentificationServerConnector(self._name, self._identification_server)
        return GSSProductInfoRetriever("GSS", self._dataSourceConfiguration, idServer)

    def getQuickViewRetriever(self):
        idServer = GSSIdentificationServerConnector(self._name, self._identification_server)
        return GSSQuickViewRetriever(self._dataSourceConfiguration, idServer)

    def getTotalCountRetriever(self):
        idServer = GSSIdentificationServerConnector(self._name, self._identification_server)
        return GSSTotalCountRetriever("GSS", self._dataSourceConfiguration, idServer)

    def getProductDownloader(self):
        idServer = GSSIdentificationServerConnector(self._name, self._identification_server)
        return GSSDownloader(self._dataSourceConfiguration, idServer)

