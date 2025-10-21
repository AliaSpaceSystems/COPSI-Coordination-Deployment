import base64
import datetime
import json
import os
import re
import shutil
import sys
import tarfile
import time
import traceback
import uuid
import xml.etree.ElementTree as ET
from enum import Enum
from typing import Union, Optional
from pydantic import Field
from fastapi import FastAPI, Depends, HTTPException
from fastapi.security import OAuth2AuthorizationCodeBearer
from jwt import PyJWKClient
import jwt
from typing import Annotated, List
from pydantic import BaseModel
from pydantic import validator
from starlette.requests import Request
from starlette.responses import StreamingResponse, JSONResponse
from starlette.types import Send

import CopsiConfiguration
import CopsiDataSource

from fastapi.middleware.cors import CORSMiddleware

import logging

from CopsiAuthentication import AuthenticationError
from CopsiConfiguration import ConfigurationHandler, QuantumHandler
from CopsiDataSource import DataSourceError
from S2EUPLauncher import S2EUPLauncher, S2EUPThread, QueueFullException, \
    ThreadQueueExecutorDealer, DataStrip, S2EUPProcessLauncher, MetaDataReader, AOIDatastrip

logger = logging.getLogger("copsi_be")

app = FastAPI()


# ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
# ssl_context.load_cert_chain(certfile='/home/ubuntu/dev/stefano/certs/cert.pem',
#                             keyfile='/home/ubuntu/dev/stefano/certs/key.pem')


class StreamingResponseHandlingExceptions(StreamingResponse):
    async def stream_response(self, send: Send) -> None:
        try:
            first_chunk_content = await self.body_iterator.__anext__()
        except CopsiDataSource.ProductNotFoundError:
            self.status_code = 404
            await send(
                {
                    "type": "http.response.start",
                    "status": self.status_code,
                    "headers": self.raw_headers,
                }
            )
            return
        except (AuthenticationError, CopsiDataSource.DatasourceAuthenticationError):
            self.status_code = 401
            await send(
                {
                    "type": "http.response.start",
                    "status": self.status_code,
                    "headers": self.raw_headers,
                }
            )
            return
        except CopsiDataSource.TokenExpired:
            self.status_code = 440
            await send(
                {
                    "type": "http.response.start",
                    "status": self.status_code,
                    "headers": self.raw_headers,
                }
            )
            return
        except CopsiDataSource.DatasourceHasNoDownloadableProductsException:
            self.status_code = 404
            await send(
                {
                    "type": "http.response.start",
                    "status": self.status_code,
                    "headers": self.raw_headers,
                }
            )
            return
        except CopsiDataSource.TokenDoesNotExist:
            self.status_code = 403
            await send(
                {
                    "type": "http.response.start",
                    "status": self.status_code,
                    "headers": self.raw_headers,
                }
            )
            return

        except Exception as ex:
            logger.debug(f"Datasource error: {type(ex)}: {str(ex)}")
            logger.debug(traceback.format_exc())
            self.status_code = 502
            await send(
                {
                    "type": "http.response.start",
                    "status": self.status_code,
                    "headers": self.raw_headers,
                }
            )
            return
        if not isinstance(first_chunk_content, bytes):
            first_chunk_content = first_chunk_content.encode(self.charset)

        await send(
            {
                "type": "http.response.start",
                "status": self.status_code,
                "headers": self.raw_headers,
            }
        )
        await send({"type": "http.response.body", "body": first_chunk_content, "more_body": True})

        async for chunk_content in self.body_iterator:
            if not isinstance(chunk_content, bytes):
                chunk_content = chunk_content.encode(self.charset)
            await send({"type": "http.response.body", "body": chunk_content, "more_body": True})

        await send({"type": "http.response.body", "body": b"", "more_body": False})


class QuickLookRequest(BaseModel):
    datasource: str
    ql_id: str


class ProductIdType(Enum):
    UNKNOWN = 0
    UUID = 1
    S3 = 2


class AOIRequest(BaseModel):
    start: str = None
    end: str = None
    datasource: str = None
    aoi_name: str = None
    datastrip: str = None


class DateRange(BaseModel):
    start: str | None = None
    end: str | None = None

    @validator("start", pre=True, always=True)
    def validate_start_end(cls, value, values):
        if value is None and values.get("end") is None:
            raise ValueError("One of 'start' or 'end' must be provided.")
        return value

    @validator("end", pre=True, always=True)
    def validate_start_end(cls, value, values):
        if value is None and values.get("start") is None:
            raise ValueError("One of 'start' or 'end' must be provided.")
        return value


class MissionAttribute(BaseModel):
    name: str = Field(..., min_length=1)
    value: Union[str, int, float, List[str], List[float], List[int]]
    valueType: str = Field(..., min_length=1)

    @validator("valueType", pre=True, always=True)
    def validate_valueType(cls, value, values):
        if value not in ["array", "string", "number", "range", "integer", "substring"]:
            raise ValueError('Only allowed choices for valueType: "array", "string", "number", "range", "integer", "substring')

        if (value == "array" and type(values.get('value')) is not list) or \
                (value == "string" and type(values.get('value')) is not str) or \
                (value == "number" and type(values.get('value')) is not float) or \
                (value == "integer" and type(values.get('value')) is not int):
            raise ValueError("Value type doesn't match the real value type")

        if value == "range":
            if type(values.get('value')) is not list:
                raise ValueError("Value type doesn't match the real value type")
            if len(values.get('value')) != 2:
                raise ValueError("Value type doesn't match the real value type")
            if type(values.get('value')[0]) not in [float, int] or type(values.get('value')[1]) not in [float, int]:
                raise ValueError("Range values must be numbers")
            if values.get('value')[0] > values.get('value')[1]:
                raise ValueError("Min value of the range must be smaller than max")
        return value

    @validator("value", pre=True, always=True)
    def validate_value(cls, value, values):
        if type(value) is str and len(value) < 1:
            raise ValueError('Value cannot be empty')
        if type(value) is list and len(value) < 1:
            raise ValueError('Value cannot be empty')
        return value


class Tag(BaseModel):

    name: str = Field(..., min_length=1)
    value: str

    @validator("value", pre=True, always=True)
    def validate_value(cls, value, values):
        if value is None or len(value) < 1:
            raise ValueError('Value cannot be empty or null')
        return value


class Mission(BaseModel):
    missionName: str = Field(..., min_length=1)
    attributes: List[MissionAttribute]
    flags: List[Tag] = None


class DateFilter(BaseModel):
    contentDate: Optional[DateRange] = None
    publicationDate: Optional[DateRange] = None


class CFI_Packet(BaseModel):
    packet_id: str
    packet_name: str

    def __init__(self, **data):
        super().__init__(**data)

    @validator("packet_id", pre=True, always=True)
    def validate_packet_id(cls, value):
        if not value or type(value) is not str:
            raise ValueError('Packet id cannot be empty or must be a string')
        if len(value) < 1:
            raise ValueError('Packet id cannot be empty')
        try:
            uuid.UUID(value)
        except ValueError:
            raise ValueError('Packet id not valid')
        return value

    @validator("packet_name", pre=True, always=True)
    def validate_packet_name(cls, value):
        if not value or type(value) is not str:
            raise ValueError('Packet name cannot be empty or must be a string')
        if len(value) < 1:
            raise ValueError('Packet name cannot be empty')
        return value


class DataStripRequest(BaseModel):
    name: str
    datasource: str
    fragments: List[CFI_Packet] | None = None


class CFI_Request(BaseModel):
    datastrips: List[DataStripRequest]
    notification_email: str
    aoi: List[List[List[List[float]]]] | None = None

    # @validator("notification_email", pre=True, always=True)
    # def validate_notification_email(cls, value, values):
    #     if type(value) is str and len(value) < 1:
    #         raise ValueError('Notification email cannot be empty')
    #     regex = r'^[\w-\.]+@([\w-]+\.)+[\w-]{2,4}$'
    #     if not re.match(regex, value):
    #         logger.error(f'Notification email not valid: {value}')
    #         raise ValueError('Notification email not valid')
    #     return value


class CFI_response(BaseModel):
    status: str
    code: int


class AuthCredentials(BaseModel):
    username: str = None
    password: str = None
    client_id: str = None
    client_secret: str = None


class DownloadRequest(BaseModel):
    datasource: str
    session_id: str
    product_id: str
    credentials: AuthCredentials = None


class InputData(BaseModel):
    session_id: str
    datasources: List[str]
    attributeFilter: List[Mission]
    dateFilter: DateFilter
    name: str
    geoFilter: List[List[List[List[float]]]]
    order: str
    skip: int
    sort: str
    top: int
    use_cache: bool = True

    # @validator("geoFilter", pre=True, always=True)
    # def validate_coordinates(cls, polygons, values):
    #     for polygon in polygons:
    #         for coordinates_couple in polygon:
    #             if len(coordinates_couple) != 2:
    #                 raise ValueError("Coordinates not valid. Only two values for points are allowed.")
    #     return polygons


# Define custom exception handler
# @app.exception_handler(Exception)
# async def http_exception_handler(request: Request, exc: HTTPException):
#     logger.debug(f"CUSTOM HANDLER: {str(exc)}, {type(exc)}")
#     return JSONResponse(
#         status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
#         content={"detail": "Resource not found"}
#     )
# Register the custom exception handler
# app.add_exception_handler(HTTPException, custom_exception_handler)

service_conf = CopsiConfiguration.ConfigurationHandler().read_configuration()
oauth_2_scheme = OAuth2AuthorizationCodeBearer(
    tokenUrl=service_conf[0],
    authorizationUrl=service_conf[1],
    refreshUrl=service_conf[2],
)

origins = [
    # "http://localhost:4200"
    "*"
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_caller_id(request: Request) -> str:
    token_header = get_token_data(request)
    return token_header['sub']


def get_token_data(request: Request) -> dict:
    authorization_header = request.headers.get('Authorization')

    if authorization_header is None:
        raise Exception("Authorization header not found")

    parts = authorization_header.split()
    if len(parts) != 2 or parts[0].lower() != 'bearer':
        raise Exception("Invalid or missing Bearer token")
    access_token = parts[1]
    url = service_conf[3]
    optional_custom_headers = {"User-agent": "custom-user-agent"}
    jwks_client = PyJWKClient(url, headers=optional_custom_headers)

    try:
        signing_key = jwks_client.get_signing_key_from_jwt(access_token)
        data = jwt.decode(
            access_token,
            signing_key.key,
            algorithms=["RS256"],
            audience="account",
            options={"verify_exp": True},
            # options={"verify_exp": False, "verify_signature": False}
        )
        return data
    except jwt.exceptions.InvalidTokenError as e:
        logger.error(f"Invalid token: {str(e)}")
        raise HTTPException(status_code=401, detail="Invalid token.")
    except jwt.exceptions.PyJWKClientConnectionError as e:
        logger.error(f"Error validating token: {str(e)}")
        raise HTTPException(status_code=500, detail="Error validating token")


async def valid_access_token(
        access_token: Annotated[str, Depends(oauth_2_scheme)]
):
    url = service_conf[3]
    optional_custom_headers = {"User-agent": "custom-user-agent"}
    jwks_client = PyJWKClient(url, headers=optional_custom_headers)

    try:
        signing_key = jwks_client.get_signing_key_from_jwt(access_token)
        data = jwt.decode(
            access_token,
            signing_key.key,
            algorithms=["RS256"],
            audience="account",
            options={"verify_exp": True},
            # options={"verify_exp": False, "verify_signature": False}
        )
        return data
    except jwt.exceptions.InvalidTokenError as e:
        logger.error(f"Invalid token: {str(e)}")
        raise HTTPException(status_code=401, detail="Invalid token.")
    except jwt.exceptions.PyJWKClientConnectionError as e:
        logger.error(f"Error validating token: {str(e)}")
        raise HTTPException(status_code=500, detail="Error validating token")


def create_cache_object(service_response: dict, user_id: str, session_id: str,
                        request: dict) -> CopsiConfiguration.Session:
    responses = list()
    for response_dict in service_response['responses']:
        response = CopsiConfiguration.Response(responses=response_dict['response'],
                                               error_code=response_dict['error_code'],
                                               error=response_dict['error'],
                                               total=response_dict['total'],
                                               datasource=response_dict['datasource'])
        # quicklooks = list()
        # if 'quicklooks' in service_response and response_dict['datasource'] in service_response['quicklooks']:
        #     quicklooks_dict: dict = service_response['quicklooks'][response_dict['datasource']]
        #     for ql_id, ql_body in quicklooks_dict.items():
        #         ql = CopsiConfiguration.QuickLook(ql_id, ql_body)
        #         quicklooks.append(ql)
        # response.quicklooks = quicklooks
        responses.append(response)
    session = CopsiConfiguration.Session(session_id=session_id,
                                         error_code=0,
                                         error=service_response['error'],
                                         responses=responses,
                                         user_id=user_id,
                                         request=request)
    return session


logger.info(f"--- COPSI BE STARTED ----")


class SearchQuery(BaseModel):
    datasources: List[str]
    query_string: str | None
    top: int
    skip: int
    order_by: str | None
    sort: str | None


def read_session(session: CopsiConfiguration.Session):
    responses = dict()
    responses['responses'] = list()
    # responses['quicklooks'] = dict()
    for response in session.responses:
        res = dict()
        res['datasource'] = response.datasource
        res['response'] = response.json_response
        res['error'] = response.error
        res['error_code'] = response.error_code
        res['total'] = response.total
        # responses['quicklooks'][response.datasource] = dict()
        # for ql in response.quicklooks:
        #     responses['quicklooks'][response.datasource][ql.packet_id] = ql.image_b64
        responses['responses'].append(res)
    responses['error'] = session.error
    responses['error_code'] = session.error_code
    return responses


def inner_get_product_info_from_cache(session_id: str, user_id: str, skip: int, top: int, datasource: str = None):
    # Leggere la sessione
    session = CopsiConfiguration.ConfigurationHandler().load_session(user_id=user_id, session_id=session_id,
                                                                     datasource=datasource, top=top, skip=skip)
    datasources = list()
    # Se non è stato passato il datasource, leggere i datasource presenti nella richiesta originale
    if datasource is not None:
        datasources.append(datasource)
    else:
        datasources = session.request['datasources']


    is_cache_up_to_date = True

    for ds in datasources:
        # Se il datasource è andato in errore è inutile fare verifiche di sorta sulla cache
        error = -1
        for response in session.responses:
            if response.datasource == ds:
                error = response.error_code
                break

        if error != 0:
            continue


        # Verificare l'esistenza del quantum su database

        response_id, missing_positions = CopsiConfiguration.ConfigurationHandler().check_quantum(user_id=user_id,
                                                                                                 session_id=session_id,
                                                                                                 datasource=ds,
                                                                                                 skip=skip,
                                                                                                 top=top)
        if response_id is None:
            continue
        logger.debug(f'missing positions: {missing_positions}')
        if len(missing_positions) != 0:

            logger.debug(f"Found response id {response_id}")

            for missing_pos in missing_positions:
                request = session.request

                request['skip'] = missing_pos
                request['top'] = CopsiConfiguration.ConfigurationHandler().get_cache_quantum_size()
                request['datasources'] = [ds]
                service_response = CopsiDataSource.search_for_products(request)

                # Aggiornare la cache
                CopsiConfiguration.ConfigurationHandler().update_response(
                    response=service_response['responses'][0]['response'],
                    datasource=ds,
                    response_id=response_id,
                    start_position=missing_pos,
                    quicklooks=[])
                is_cache_up_to_date = False

    if not is_cache_up_to_date:
        session = CopsiConfiguration.ConfigurationHandler().load_session(user_id=user_id, session_id=session_id,
                                                                         datasource=datasource, top=top, skip=skip)
    response = read_session(session)
    return response


def get_filename(path: str) -> str:
    return os.path.basename(path)


def is_UUID(_id: str) -> bool:
    try:
        uuid_obj = uuid.UUID(_id)
    except ValueError:
        return False
    return True


def is_s3_path(path: str) -> bool:
    s3_regex = r'^s3://[a-zA-Z0-9.-]+(/[a-zA-Z0-9-._]+)*$'
    if re.match(s3_regex, path):
        return True
    else:
        return False


def get_product_id_type(_id: str) -> ProductIdType:
    if is_UUID(_id):
        return ProductIdType.UUID
    elif is_s3_path(_id):
        return ProductIdType.S3
    else:
        return ProductIdType.UNKNOWN


class PROCESS_TYPE(Enum):
    FRAGMENTS = 0
    DATASTRIPS = 1
    AOI = 2
    INVALID = 3


def get_process_type(process_input: CFI_Request) -> PROCESS_TYPE:
    aoi_is_present = process_input.aoi is not None and len(process_input.aoi) != 0
    there_is_a_datastrip_without_fragments = False
    there_is_a_datastrip_with_fragments = False
    if process_input.datastrips is None or len(process_input.datastrips) == 0:
        return PROCESS_TYPE.INVALID
    for ds in process_input.datastrips:
        if ds.fragments is None or len(ds.fragments) == 0:
            there_is_a_datastrip_without_fragments = True
        else:
            there_is_a_datastrip_with_fragments = True
    if there_is_a_datastrip_without_fragments and there_is_a_datastrip_with_fragments:
        return PROCESS_TYPE.INVALID
    if aoi_is_present and there_is_a_datastrip_with_fragments:
        return PROCESS_TYPE.INVALID
    if aoi_is_present:
        return PROCESS_TYPE.AOI
    if there_is_a_datastrip_with_fragments:
        return PROCESS_TYPE.FRAGMENTS
    else:
        return PROCESS_TYPE.DATASTRIPS


def build_search_request(datastrip: DataStripRequest, aoi: List[List[List[List[float]]]] = None) -> dict:
    request_dictionary = dict()

    request_dictionary['datasources'] = list()
    request_dictionary['datasources'].append(datastrip.datasource)

    request_dictionary['attributeFilter'] = list()

    search_attribute = dict()
    search_attribute['name'] = 'datastripId'
    if datastrip.datasource == 'S2A PRIP ATOS':
        search_attribute['value'] = os.path.splitext(datastrip.name)[0]
    else:
        search_attribute['value'] = datastrip.name
    search_attribute['valueType'] = 'string'

    attribute_filter = dict()
    attribute_filter['missionName'] = 'SENTINEL-2'
    attribute_filter['attributes'] = list()
    attribute_filter['attributes'].append(search_attribute)

    request_dictionary['attributeFilter'].append(attribute_filter)

    request_dictionary['dateFilter'] = dict()
    request_dictionary['dateFilter']['publicationDate'] = None
    request_dictionary['dateFilter']['contentDate'] = None

    request_dictionary['name'] = str()
    request_dictionary['order'] = 'PublicationDate'
    request_dictionary['skip'] = 0
    # request_dictionary['top'] = 1000
    request_dictionary['sort'] = 'desc'
    request_dictionary['session_id'] = 'NO_SESSION'
    request_dictionary['user_cache'] = False
    if aoi is not None and len(aoi) != 0:
        request_dictionary['geoFilter'] = aoi
    else:
        request_dictionary['geoFilter'] = list()

    return request_dictionary


def build_search_request_from_dict(datastrip: dict, aoi: List[List[List[List[float]]]] = None) -> dict:
    request_dictionary = dict()

    request_dictionary['datasources'] = list()
    request_dictionary['datasources'].append(datastrip['datasource'])

    request_dictionary['attributeFilter'] = list()

    search_attribute = dict()
    search_attribute['name'] = 'datastripId'
    if datastrip['datasource'] == 'CDSE':
        search_attribute['value'] = datastrip['name']
    else:
        search_attribute['value'] = os.path.splitext(datastrip['name'])[0]
    search_attribute['valueType'] = 'string'

    attribute_filter = dict()
    attribute_filter['missionName'] = 'SENTINEL-2'
    attribute_filter['attributes'] = list()
    attribute_filter['attributes'].append(search_attribute)

    request_dictionary['attributeFilter'].append(attribute_filter)

    request_dictionary['dateFilter'] = dict()
    request_dictionary['dateFilter']['publicationDate'] = None
    request_dictionary['dateFilter']['contentDate'] = None

    request_dictionary['name'] = str()
    request_dictionary['order'] = 'PublicationDate'
    request_dictionary['skip'] = 0
    # request_dictionary['top'] = 1000
    request_dictionary['sort'] = 'desc'
    request_dictionary['session_id'] = 'NO_SESSION'
    request_dictionary['user_cache'] = False
    if aoi is not None:
        request_dictionary['geoFilter'] = aoi
    else:
        request_dictionary['geoFilter'] = list()

    return request_dictionary


def build_get_fragments_search_request(datasource: str, datastrip_id: str) -> dict:
    request_dictionary = dict()

    request_dictionary['datasources'] = list()
    request_dictionary['datasources'].append(datasource)

    request_dictionary['attributeFilter'] = list()

    search_attribute = dict()
    search_attribute['name'] = 'datastripId'
    search_attribute['value'] = datastrip_id
    search_attribute['valueType'] = 'string'

    attribute_filter = dict()
    attribute_filter['missionName'] = 'SENTINEL-2'
    attribute_filter['attributes'] = list()
    attribute_filter['attributes'].append(search_attribute)

    request_dictionary['attributeFilter'].append(attribute_filter)

    request_dictionary['dateFilter'] = dict()
    request_dictionary['dateFilter']['publicationDate'] = None
    request_dictionary['dateFilter']['contentDate'] = None

    request_dictionary['filter'] = str()
    request_dictionary['name'] = str()
    request_dictionary['order'] = 'PublicationDate'
    request_dictionary['skip'] = 0
    request_dictionary['sort'] = 'desc'
    request_dictionary['session_id'] = 'NO_SESSION'
    request_dictionary['user_cache'] = False
    request_dictionary['geoFilter'] = list()

    return request_dictionary


def get_aoi_search_interval() -> tuple[str, str]:
    """
    This function returns a search interval.
    The interval starts from 30 minutes ago to 15 minutes ago
    The dates are in UTC and returned in string representation in Zulu timezone
    :return: (start time, end time)
    """
    now = datetime.datetime.utcnow()
    now_str = now.strftime('%Y-%m-%dT%H:%M:%S.000Z')
    print(f'Now {now_str}')
    end_time = now - datetime.timedelta(minutes=15)
    start_time = now - datetime.timedelta(minutes=30)
    print(f'Start: {start_time}')
    print(f'End: {end_time}')
    return start_time.strftime('%Y-%m-%dT%H:%M:%S.000Z'), end_time.strftime('%Y-%m-%dT%H:%M:%S.000Z')
    # return ('2024-09-15T00:00:00.000Z', '2024-09-15T03:00:00.000Z')


def build_datastrips_search_request(datasource: str,
                                    aoi: list[list[list[float]]],
                                    start_date: str = None,
                                    end_date: str = None,
                                    datastrip_id: str = None) -> dict:
    """
    Creates a search request for L1B level products.
    The cache is disabled in this search
    :param datasource: The datasource where to search
    :param aoi: The area of interest
    :param start_date: The start date
    :param end_date: The end date
    :return: a query dictionary
    """
    request_dictionary = dict()

    request_dictionary['datasources'] = list()
    request_dictionary['datasources'].append(datasource)

    request_dictionary['attributeFilter'] = list()

    search_attribute2 = dict()
    search_attribute2['name'] = 'platformSerialIdentifier'
    search_attribute2['value'] = 'C'
    search_attribute2['valueType'] = 'string'

    attribute_filter = dict()
    attribute_filter['missionName'] = 'SENTINEL-2'
    attribute_filter['attributes'] = list()
    attribute_filter['attributes'].append(search_attribute2)

    request_dictionary['attributeFilter'].append(attribute_filter)
    request_dictionary['dateFilter'] = dict()

    if start_date is not None or end_date is not None:
        request_dictionary['dateFilter']['publicationDate'] = dict()
        if start_date is not None:
            request_dictionary['dateFilter']['publicationDate']['start'] = start_date
        if end_date is not None:
            request_dictionary['dateFilter']['publicationDate']['end'] = end_date
    else:
        request_dictionary['dateFilter']['publicationDate'] = None
    request_dictionary['dateFilter']['contentDate'] = None
    if datastrip_id is None:
        request_dictionary['name'] = "MSI_L1B_DS"
    else:
        request_dictionary['name'] = f"{datastrip_id}"
    request_dictionary['order'] = 'PublicationDate'
    request_dictionary['skip'] = 0
    request_dictionary['sort'] = 'desc'
    request_dictionary['session_id'] = 'NO_SESSION'
    request_dictionary['user_cache'] = False
    request_dictionary['geoFilter'] = list()
    request_dictionary['geoFilter'].append(aoi)

    return request_dictionary


def check_datastrip_completeness(datastrip_id: str, datasource: str) -> bool:
    logger.debug('INIZIO VERIFICA DI COMPLETEZZA')
    download_dir = '/tmp'
    try:
        # download del pacchetto (con cache)
        processor_configuration = CopsiConfiguration.ConfigurationHandler().get_processor_configuration("processor_alia")
        cache_dir = processor_configuration['cache_directory']
        datastrip = DataStrip(datasource=datasource, name=datastrip_id, cache_dir=cache_dir, fragments=[])
        datastrip.download(outdir=download_dir)
        shutil.move(os.path.join(download_dir, datastrip_id), os.path.join(download_dir, datastrip_id+'.tar'))
        # apertura del pacchetto
        tar = tarfile.open(os.path.join(download_dir, datastrip_id+'.tar'))
        tar.extractall(path=download_dir)
        tar.close()

        # lettura numero di elementi attesi
        saflop_file = os.path.join(os.path.join(download_dir, datastrip_id),
                                   MetaDataReader.find_xml_files(os.path.join(download_dir, datastrip_id),
                                                                 ['MTD'])[0])

        saflop_tree = ET.parse(saflop_file)
        saflop_xml = saflop_tree.getroot()

        granules_tags = saflop_xml.findall(".//Granule")
        granules = list()
        for granule in granules_tags:
            granules.append(granule.get('granuleId'))
        logger.debug(len(granules))

        # Asks the datasource for fragments
        search_dictionary = build_get_fragments_search_request(datasource=datasource, datastrip_id=datastrip_id)
        service_response = CopsiDataSource.search_for_products(filter_params=search_dictionary, with_ql=False)

        if service_response['responses'][0]['error'] is not None:
            return False

        return_fragments_number = service_response['responses'][0]['total']
        return return_fragments_number == len(granules)
    finally:
        # pulizia directory e cache
        os.remove(os.path.join(download_dir, datastrip_id+'.tar'))
        shutil.rmtree(os.path.join(download_dir, datastrip_id))
        return True


@app.post("/get_product", dependencies=[Depends(valid_access_token)])
def get_product(request: DownloadRequest):
    auth_credentials = None
    if request.credentials is not None:
        auth_credentials = CopsiDataSource.DownloadCredentials()
        auth_credentials.username = request.credentials.username
        auth_credentials.password = request.credentials.password
        auth_credentials.client_id = request.credentials.client_id
        auth_credentials.client_secret = request.credentials.client_secret
    downloader = (CopsiDataSource.DataSourceConnectorAbstractFactory.getSourceConnectorFactory(
        request.datasource).getProductDownloader()).downloader(_id=request.product_id,
                                                               session_id=request.session_id,
                                                               credentials=auth_credentials)
    response = StreamingResponseHandlingExceptions(
        content=downloader,
    )
    return response


@app.get("/get_session_id")
def get_session_id():
    return uuid.uuid4()


@app.get("/get_products_info_from_cache", dependencies=[Depends(valid_access_token)])
def get_product_info_from_cache(session_id: str, skip: int, top: int, datasource: str = None, r: Request = None):
    user_id = get_caller_id(r)
    return inner_get_product_info_from_cache(session_id=session_id, datasource=datasource, user_id=user_id, skip=skip,
                                             top=top)


@app.post("/process_with_cfi", dependencies=[Depends(valid_access_token)])
def process_packet_with_CFE(request: CFI_Request) -> CFI_response:
    logger.debug(f"Input reqest: {request.model_dump()}")
    if CopsiConfiguration.ConfigurationHandler().is_eup_production_enalbled().lower() != 'true':
        return CFI_response(status='EUP production disabled', code=-3)
    processor_configuration = CopsiConfiguration.ConfigurationHandler().get_processor_configuration("processor_alia")
    launcher = S2EUPLauncher(output_dir=processor_configuration['download_directory'],
                             processor_directory=processor_configuration['processor_directory'],
                             processed_product_output_dir=processor_configuration['processed_product_output_directory'],
                             email_server=processor_configuration['email_server_id'],
                             user_email_address=request.notification_email,
                             cache_directory=processor_configuration['cache_directory'])
    logger.debug(f"Area di interesse:\n{request.aoi}")
    process_type = get_process_type(request)
    logger.debug(f"PROCESS TYPE: {process_type}")

    if process_type == PROCESS_TYPE.INVALID:
        return CFI_response(status='Invalid request', code=-1)

    if process_type == PROCESS_TYPE.AOI or process_type == PROCESS_TYPE.DATASTRIPS:
        datastrips = request.datastrips
        aoi = request.aoi
        for datastrip in datastrips:
            search_dictionary = build_search_request(datastrip=datastrip, aoi=aoi)
            logger.debug(f"SEARCH DICTIONARY: {search_dictionary}")
            service_response = CopsiDataSource.search_for_products(filter_params=search_dictionary, with_ql=False)
            if len(service_response['responses'][0]) == 0:
                return CFI_response(status=f'No granules found for datastrip {datastrip.name}', code=-2)
            if service_response['responses'][0]['error'] is not None:
                return CFI_response(status=f'Error searching granules or tiles for datastrip {datastrip.name}', code=-3)
            fragments_data = service_response['responses'][0]['response']['value']
            for fragment_data in fragments_data:
                logger.debug(f"""{fragment_data['Id']}
{fragment_data['Name']}""")
                packet_dict = dict()
                packet_dict['packet_id'] = fragment_data['Id']
                packet_dict['packet_name'] = fragment_data['Name']

                fragment = CFI_Packet.parse_obj(packet_dict)
                datastrip.fragments.append(fragment)

    datastrips = list()
    for datastrip in request.datastrips:
        input_files = list()
        logger.debug(f"Fragments: {datastrip.fragments}")
        for fragment in datastrip.fragments:
            input_files.append((fragment.packet_id, fragment.packet_name))
        try:
            ds = DataStrip(name=datastrip.name,
                           datasource=datastrip.datasource,
                           fragments=input_files,
                           cache_dir=processor_configuration['cache_directory'])
            datastrips.append(ds)
        except ValueError as err:
            logger.error(f"Error creating the fragment set. {str(err)}")
            return CFI_response(status='Error creating the fragment set', code=-1)
    thread = S2EUPThread(datastrips=datastrips,
                         launcher=launcher,
                         durability=3)
    threadQueueExecutor = ThreadQueueExecutorDealer().get_executor()
    try:
        threadQueueExecutor.submit(thread)
    except QueueFullException:
        logger.warning("Too many CFI process requests!")
        response = CFI_response(status='Too many process requests', code=-2)
        return response
    response = CFI_response(status='Ok', code=0)
    return response


@app.post("/get_products_info", dependencies=[Depends(valid_access_token)])
def get_products_info(request: InputData, r: Request):
    user_id = get_caller_id(r)
    request_dict = json.loads(request.json())
    logger.debug(f"Richiesta: {request_dict}")

    top = request_dict['top']
    skip = request_dict['skip']
    quantum_handler = CopsiConfiguration.QuantumHandler(
        CopsiConfiguration.ConfigurationHandler().get_cache_quantum_size())
    start_quantum = quantum_handler.calculate_quantum(skip)
    last_quantum = quantum_handler.calculate_quantum(top + skip - 1)

    logger.debug(f'start_quantum: {start_quantum} - last_quantum: {last_quantum}')

    first_quantum_start_position, _ = quantum_handler.get_quantum_borders(start_quantum)
    _, last_quantum_last_position = quantum_handler.get_quantum_borders(last_quantum)

    logger.debug(f"Start: {first_quantum_start_position}, Stop: {last_quantum_last_position}")
    request_dict['top'] = last_quantum_last_position - first_quantum_start_position + 1
    request_dict['skip'] = first_quantum_start_position
    service_response = CopsiDataSource.search_for_products(request_dict)

    if request_dict['use_cache']:
        cache_object = create_cache_object(service_response, user_id=user_id, session_id=request.session_id,
                                           request=dict(request_dict))
        logger.debug("Salvataggio in cache")
        CopsiConfiguration.ConfigurationHandler().save_session(cache_object, first_quantum_start_position)
        logger.debug("Rilettura dalla cache")
        res = inner_get_product_info_from_cache(session_id=request.session_id, top=top, skip=skip, user_id=user_id)
        logger.debug("Rilettura dalla cache terminata")
    else:
        res = service_response
    return res


@app.post("/get_request_query", dependencies=[Depends(valid_access_token)])
def get_request_query(request: InputData, r: Request):
    request_dict = json.loads(request.json())
    logger.debug(f"Richiesta: {request_dict}")

    top = request_dict['top']
    skip = request_dict['skip']
    quantum_handler = CopsiConfiguration.QuantumHandler(
        CopsiConfiguration.ConfigurationHandler().get_cache_quantum_size())
    start_quantum = quantum_handler.calculate_quantum(skip)
    last_quantum = quantum_handler.calculate_quantum(top + skip - 1)

    logger.debug(f'start_quantum: {start_quantum} - last_quantum: {last_quantum}')

    first_quantum_start_position, _ = quantum_handler.get_quantum_borders(start_quantum)
    _, last_quantum_last_position = quantum_handler.get_quantum_borders(last_quantum)

    logger.debug(f"Start: {first_quantum_start_position}, Stop: {last_quantum_last_position}")
    request_dict['top'] = last_quantum_last_position - first_quantum_start_position + 1
    request_dict['skip'] = first_quantum_start_position
    service_response = CopsiDataSource.search_for_products(request_dict, dummy=True)
    logger.debug(service_response)
    for res in service_response['responses']:
        del res['total']
        del res['error']
        del res['error_code']
        del res['response']
    res = service_response
    return res


@app.get("/get_datasources", dependencies=[Depends(valid_access_token)])
async def get_datasources(request: Request):
    user_id = get_caller_id(request)
    logger.info('Received call for datasources list.')
    logger.debug(f'User id: {user_id}')
    response = dict()
    try:
        response['datasources'] = CopsiConfiguration.ConfigurationHandler().get_allowed_datasources(user_id)
        response['error'] = None
    except CopsiConfiguration.ConfigurationError as error:
        response['error'] = error
        response['datasources'] = list()
        logger.error(error)
    except:
        _, err, _ = sys.exc_info()
        response['error'] = "Generic error"
        response['datasources'] = list()
        logger.error(err)
    return response


@app.post("/get_quicklook", dependencies=[Depends(valid_access_token)])
def download_ql(request: QuickLookRequest):
    datasource = request.datasource
    ql_id = request.ql_id
    retriever = CopsiDataSource.DataSourceConnectorAbstractFactory.getSourceConnectorFactory(
                    datasource).getQuickViewRetriever()
    retriever.configure(product_id=ql_id)
    retriever.start()
    retriever.join()
    response = dict()
    response['error'] = 'Ok'
    response['code'] = 0
    try:
        ql_b64 = base64.b64encode(retriever.response)
    except DataSourceError as err:
        response['error'] = str(err)
        response['code'] = -1
        ql_b64 = None
    response['ql'] = ql_b64

    return response


@app.post("/process_aoi", dependencies=[Depends(valid_access_token)])
def process_aoi(date_request: AOIRequest = None) -> CFI_response:
    if date_request is None or date_request.datasource is None:
        _datasource = CopsiConfiguration.ConfigurationHandler().get_aoi_datasource()
    else:
        _datasource = date_request.datasource
        logger.debug(f"AOI passed from caller: {date_request.aoi_name}")

    if date_request is None:
        aois = CopsiConfiguration.ConfigurationHandler().read_aoi()
    else:
        aois = CopsiConfiguration.ConfigurationHandler().read_aoi(date_request.aoi_name)
    logger.debug(f"AOI da utilizzare: {[n.name for n in aois]}")

    if date_request is None:
        start_date, end_date = get_aoi_search_interval()
    elif date_request.datastrip is not None:
        start_date, end_date = None, None
    elif None in (date_request.start, date_request.end):
        start_date, end_date = get_aoi_search_interval()
    else:
        start_date, end_date = date_request.start, date_request.end

    datastrip_id = None
    if date_request is not None and date_request.datastrip is not None:
        datastrip_id = date_request.datastrip

    logger.debug(f"Datasource: {_datasource}")
    logger.debug(f"Datastrip: {datastrip_id}")
    logger.debug(f"Date range: {start_date} - {end_date}")
    aoi_datastrips = dict()

    """
    Ciclo di ricerca dei datastrip legati all'AOI.
    Per ogni AOI ricerca i datastrip nell'intervallo di tempo
    Al termine costruisce una struttura dati contenente tutte le informazioni ricavate (aoi_datastrips)
    """
    for counter, aoi in enumerate(aois):
        logger.debug(f"---AOI {counter + 1} of {len(aois)}: {aoi.name}")
        time.sleep(0.5)
        datastrip_search_query = build_datastrips_search_request(datasource=_datasource,
                                                                 aoi=aoi.coordinates,
                                                                 start_date=start_date,
                                                                 end_date=end_date,
                                                                 datastrip_id=datastrip_id)
        # logger.debug(f"Query di ricerca: {datastrip_search_query}")
        service_response = CopsiDataSource.search_for_products(filter_params=datastrip_search_query, with_ql=False)
        total_results = service_response['responses'][0]['total']
        if len(service_response['responses'][0]) == 0:
            CopsiConfiguration.ConfigurationHandler().log_aoi(datasource=_datasource,
                                                              aoi_name=aoi.name,
                                                              date_start=start_date,
                                                              date_end=end_date,
                                                              aoi=aoi.coordinates,
                                                              status_code=7,
                                                              status_message='No datastrtip found',
                                                              process_id="NO PROCESS"
                                                              )
            continue
        if service_response['responses'][0]['error'] is not None:
            CopsiConfiguration.ConfigurationHandler().log_aoi(datasource=_datasource,
                                                              aoi_name=aoi.name,
                                                              date_start=start_date,
                                                              date_end=end_date,
                                                              aoi=aoi.coordinates,
                                                              status_code=8,
                                                              status_message='Error looking for datastrips',
                                                              process_id="NO PROCESS"
                                                              )
            continue

        """
        Se sono stati trovati datastrip questi vengono inseriti in una struttura dati contenete la query di avvio
        del processamento eup.
        I singoli granuli verranno inseriti nella stessa richiesta successivamente prima della chiamata di avvio.
        """
        if total_results != 0:
            logger.debug(
                f"TROVATI {total_results} DATASTRIPS")
            datastrips = dict()
            datastrips['notification_email'] = ''
            datastrips['aoi'] = [aoi.coordinates]
            datastrips['datastrips'] = list()
            for ds in service_response['responses'][0]['response']['value']:
                logger.debug(f"DATASTRIP: {ds['Name']}")
                datastrip = dict()
                datastrip['name'] = ds['Name']
                datastrip['fragments'] = list()
                datastrip['datasource'] = _datasource
                datastrip['postponed'] = False
                # Quando un datastrip viene passato in una richiesta gli viene assegnato un process id
                datastrip['process_id'] = uuid.uuid4()
                datastrip['start_date'] = start_date
                datastrip['end_date'] = end_date
                datastrip['aoi_name'] = aoi.name
                datastrip['aoi'] = aoi.coordinates

                datastrips['datastrips'].append(datastrip)
            aoi_datastrips[aoi.name] = datastrips
    logger.debug(aoi_datastrips)

    posponed_datastrips = list()

    """
    Ciclo di processamento postponed datastrips.
    Vengono letti i processamenti posposti e vengono verificati.
    Se il datastrip è intero o il numero di retry è uguale a 3 verrà inserito nella lista dei processamenti di avviare 
    e cancellato da database, altrimenti verrà incrementato il contatore delle retry
    """
    postponed_processes = CopsiConfiguration.ConfigurationHandler().read_postponed_processes()
    for p in postponed_processes:
        logger.debug(str(p))
        if p.attempts != 3 and not check_datastrip_completeness(datastrip_id=p.datastrip_id, datasource=_datasource):
            CopsiConfiguration.ConfigurationHandler().increment_attempts(p.process_id)
            logger.debug(f"Postposizione {p.process_id} perché incompleto")
        else:
            if p.attempts == 3:
                if not p.force_execution:
                    CopsiConfiguration.ConfigurationHandler().log_aoi(process_id=p.process_id,
                                                                      aoi_name=p.aoi_name,
                                                                      datastrip_id=p.datastrip_id,
                                                                      date_end=p.end_date,
                                                                      date_start=p.start_date,
                                                                      aoi=p.aoi,
                                                                      datasource=p.datasource,
                                                                      status_code=100,
                                                                      status_message="Process Failed"
                                                                      )
                    CopsiConfiguration.ConfigurationHandler().delete_postponed_process(p.process_id)
                    continue

            logger.debug(f"{p.process_id} selected for processing")
            aoi_data = dict()
            aoi_data['datastrips'] = list()
            aoi_data['aoi'] = p.aoi
            ds_data = dict()
            ds_data['name'] = p.datastrip_id
            ds_data['datasource'] = _datasource
            ds_data['fragments'] = list()
            ds_data['postponed'] = True
            ds_data['process_id'] = p.process_id
            ds_data['start_date'] = p.start_date
            ds_data['end_date'] = p.end_date
            ds_data['aoi_name'] = p.aoi_name
            ds_data['aoi'] = p.aoi

            aoi_data['datastrips'].append(ds_data)
            aoi_datastrips[f'{p.aoi_name}_{p.process_id}_retry'] = aoi_data
            if p.force_execution:
                CopsiConfiguration.ConfigurationHandler().delete_postponed_process(p.process_id)
    """
    Ciclo di processamento delle AOI
    """
    for aoiName, process_input in aoi_datastrips.items():
        logger.debug(f"Elaborazione aoi {aoiName}")
        """
        Ciclo di ricerca dei granuli associati ai datastrip dell'AOI (inner datastrip)
        """
        for datastrip_pos, inner_datastrip in enumerate(process_input['datastrips']):
            logger.debug(f"Inizio ricerca frammenti per {inner_datastrip['name']}")
            # Verifica di completezza ed eventuale posposizione dell'elaborazione del datastrip
            datastrip_complete = check_datastrip_completeness(datastrip_id=inner_datastrip['name'],
                                                              datasource=_datasource)
            if not datastrip_complete and not inner_datastrip['postponed']:
                logger.debug("Postposizione perché incompleto")
                CopsiConfiguration.ConfigurationHandler().add_postponed_process(datasource=_datasource,
                                                                                datastrip_id=inner_datastrip['name'],
                                                                                aoi=[inner_datastrip['aoi']],
                                                                                date_end=inner_datastrip['end_date'],
                                                                                date_start=inner_datastrip[
                                                                                    'start_date'],
                                                                                aoi_name=inner_datastrip['aoi_name'],
                                                                                process_id=inner_datastrip['process_id']
                                                                                )
                logger.debug("Inserimento nella lista dei processi postposti")
                logger.debug(f"Postponed processing for {inner_datastrip['name']}")
                posponed_datastrips.append(inner_datastrip['name'])
                CopsiConfiguration.ConfigurationHandler().log_aoi(datasource=_datasource,
                                                                  datastrip_id=inner_datastrip['name'],
                                                                  aoi_name=inner_datastrip['aoi_name'],
                                                                  date_start=inner_datastrip['start_date'],
                                                                  date_end=inner_datastrip['end_date'],
                                                                  aoi=inner_datastrip['aoi'],
                                                                  status_code=1,
                                                                  status_message='Process postponed',
                                                                  process_id=inner_datastrip['process_id']
                                                                  )
                logger.debug("Inserito log di postposizione")
                continue

            """
            Costruzione query per la ricerca dei frammenti del datastrip interssati dalla AOI
            """
            search_dictionary = build_search_request_from_dict(datastrip=inner_datastrip, aoi=process_input['aoi'])
            service_response = CopsiDataSource.search_for_products(filter_params=search_dictionary, with_ql=False)
            if len(service_response['responses'][0]) == 0:
                CopsiConfiguration.ConfigurationHandler().log_aoi(datasource=_datasource,
                                                                  datastrip_id=inner_datastrip['name'],
                                                                  aoi_name=inner_datastrip['aoi_name'],
                                                                  date_start=inner_datastrip['start_date'],
                                                                  date_end=inner_datastrip['end_date'],
                                                                  aoi=inner_datastrip['aoi'],
                                                                  process_id=inner_datastrip['process_id'],
                                                                  status_code=2,
                                                                  status_message="NO Pdis avaliable for this DS. Processing will be skipped."
                                                                  )
                continue
            if service_response['responses'][0]['error'] is not None:
                CopsiConfiguration.ConfigurationHandler().log_aoi(datasource=_datasource,
                                                                  datastrip_id=inner_datastrip["name"],
                                                                  aoi_name=inner_datastrip['aoi_name'],
                                                                  date_start=inner_datastrip['start_date'],
                                                                  date_end=inner_datastrip['end_date'],
                                                                  aoi=inner_datastrip['aoi'],
                                                                  status_code=3,
                                                                  status_message=f"Error looking for granules. {service_response['responses'][0]['error']}",
                                                                  process_id=inner_datastrip['process_id'])
                continue
            fragments_data = service_response['responses'][0]['response']['value']
            logger.debug(f"Numero di frammenti trovati {len(fragments_data)}")
            """
            Popolamento della parte di richiesta dell'avvio del processamewnto EUP relativa ai frammenti del datastrip
            corrente
            """
            for fragment_data in fragments_data:
                packet_dict = dict()
                packet_dict['packet_id'] = fragment_data['Id']
                packet_dict['packet_name'] = fragment_data['Name']
                inner_datastrip['fragments'].append(packet_dict)


    logger.debug(f"process request: {aoi_datastrips}")

    processor_configuration = CopsiConfiguration.ConfigurationHandler().get_processor_configuration("processor_alia")
    launcher = S2EUPProcessLauncher(output_dir=processor_configuration['download_directory'],
                                    processor_directory=processor_configuration['processor_directory'],
                                    processed_product_output_dir=processor_configuration[
                                        'processed_product_output_directory'],
                                    email_server=processor_configuration['email_server_id'],
                                    user_email_address="",
                                    cache_directory=processor_configuration['cache_directory'])

    """
    Ciclo di avvio del processamento delle AOI
    """
    for aoi_name, request in aoi_datastrips.items():
        logger.debug(f"Avvio del processamento per {aoi_name}")
        logger.debug(f"Datastrip {request}")
        datastrips = list()
        for datastrip in request['datastrips']:
            if datastrip['name'] in posponed_datastrips:
                continue
            input_files = list()
            if len(datastrip['fragments']) == 0:
                logger.debug("NO granules found!")
                
                try:
                    CopsiConfiguration.ConfigurationHandler().log_aoi(datasource=_datasource,
                                                                      datastrip_id=datastrip["name"],
                                                                      aoi_name=datastrip['aoi_name'],
                                                                      date_start=datastrip['start_date'],
                                                                      date_end=datastrip['end_date'],
                                                                      aoi=datastrip['aoi'],
                                                                      status_code=7,
                                                                      status_message=f"No granules found",
                                                                      process_id=datastrip['process_id'])
                except Exception as e:
                    logger.error(f"{type(e)}: {str(e)}")

                continue

            for fragment in datastrip['fragments']:
                input_files.append((fragment['packet_id'], fragment['packet_name']))
            try:

                ds = AOIDatastrip(name=datastrip['name'],
                                  datasource=datastrip['datasource'],
                                  fragments=input_files,
                                  aoi_name=datastrip['aoi_name'],
                                  start_date=datastrip['start_date'],
                                  end_date=datastrip['end_date'],
                                  aoi=datastrip['aoi'],
                                  process_id=datastrip['process_id'],
                                  cache_dir=processor_configuration['cache_directory'])
                datastrips.append(ds)
            except ValueError as err:
                CopsiConfiguration.ConfigurationHandler().log_aoi(datasource=_datasource,
                                                                  datastrip_id=datastrip['name'],
                                                                  aoi_name=datastrip['aoi_name'],
                                                                  aoi=datastrip['aoi'],
                                                                  date_start=inner_datastrip['start_date'],
                                                                  date_end=inner_datastrip['end_date'],
                                                                  status_code=5,
                                                                  status_message=f"Error creating datastrip group. {type(err)}. {str(err)}",
                                                                  process_id="NO PROCESS")

                logger.error(f"Error creating the fragment set. {str(err)}")
                continue
        if len(datastrips) != 0:
            thread = S2EUPThread(datastrips=datastrips,
                                 launcher=launcher,
                                 durability=365)
            threadQueueExecutor = ThreadQueueExecutorDealer().get_executor()
            try:
                threadQueueExecutor.submit(thread)
            except QueueFullException:
                logger.warning("Too many CFI process requests!")
                for datastrip in datastrips:
                    CopsiConfiguration.ConfigurationHandler().log_aoi(datasource=_datasource,
                                                                      datastrip_id=datastrip['name'],
                                                                      aoi_name=datastrip['aoi_name'],
                                                                      aoi=datastrip['aoi'],
                                                                      date_start=datastrip['start_date'],
                                                                      date_end=datastrip['end_date'],
                                                                      status_code=6,
                                                                      status_message=f"Thread queue full",
                                                                      process_id="NO PROCESS")
                response = CFI_response(status='Too many process requests', code=-2)
                return response
    return CFI_response(status=f'Ok', code=0)
