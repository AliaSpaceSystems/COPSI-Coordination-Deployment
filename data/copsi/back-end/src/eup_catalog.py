import logging
import os
import time
from enum import Enum
from urllib.parse import urlparse
from typing import List, cast, Collection, Union, TypeVar
from datetime import datetime as Datetime

import boto3
from elasticsearch import Elasticsearch
from multipledispatch import dispatch

import pystac
from pystac import Catalog, CatalogType, HREF, Item, Asset, Link
from pystac.catalog import C
from pystac.layout import HrefLayoutStrategy
from pystac.stac_io import DefaultStacIO

from typing import Dict, Any

import CopsiConfiguration

logger = logging.getLogger("copsi_be")

S = TypeVar("S", bound="STACObject")

class SORTING_ORDER(Enum):
    ASCENDING = 1
    DESCENDING = 2

class DocumentNotFoundError(Exception):
    pass

def read_large_file_into_buffer(file_path):
    with open(file_path, 'rb') as file:
        file_contents = file.read()
    return file_contents


def cql2_dict_to_es(cql_dict: Dict[str, Any]) -> Dict[str, Any]:
    def translate_node(node: Dict[str, Any]) -> Dict[str, Any]:
        if node['op'] == 'and':
            return {
                "bool": {
                    "must": [translate_node(arg) for arg in node['args']]
                }
            }
        elif node['op'] == 'or':
            return {
                "bool": {
                    "should": [translate_node(arg) for arg in node['args']]
                }
            }
        elif node['op'] == 'not':
            return {
                "bool": {
                    "must_not": translate_node(node['args'][0])
                }
            }
        elif node['op'] == '=':
            field = node['args'][0]['property']
            value = node['args'][1]
            if type(value) == str:
                return {"term": {field: value}}
            else:
                return {
                    "range": {
                        field: {
                            "gte": value,
                            "lte": value
                        }
                    }
                }
        elif node['op'] == '<=':
            field = node['args'][0]['property']
            value = node['args'][1]
            return {
                "range": {
                    field: {
                        "lte": value
                    }
                }
            }
        elif node['op'] == '<':
            field = node['args'][0]['property']
            value = node['args'][1]
            return {
                "range": {
                    field: {
                        "lt": value
                    }
                }
            }
        elif node['op'] == '>=':
            field = node['args'][0]['property']
            value = node['args'][1]
            return {
                "range": {
                    field: {
                        "gte": value
                    }
                }
            }
        elif node['op'] == '>':
            field = node['args'][0]['property']
            value = node['args'][1]
            return {
                "range": {
                    field: {
                        "gt": value
                    }
                }
            }
        elif node['op'] == 't_overlaps':
            print(node)
            field = node['args'][0]['property']
            interval = node['args'][1]['interval']
            start, end = interval
            return {
                "range": {
                    field: {
                        "gte": start,
                        "lte": end
                    }
                }
            }
        elif node['op'] == 's_intersects':
            field = node['args'][0]['property']
            geometry = node['args'][1]['coordinates']
            return {
                "bool": {
                    "filter": {
                        "geo_shape": {
                            field: {
                                "shape": {
                                    "type": "multipolygon",
                                    "coordinates": geometry
                                },
                                "relation": "intersects"
                            }
                        }
                    }
                }
            }
        elif node['op'] == 'between':
            field = node['args'][0]['property']
            start = node['args'][1]
            end = node['args'][2]
            return {
                "range": {
                    field: {
                        "gte": start,
                        "lte": end
                    }
                }
            }
        else:
            raise ValueError(f"Unsupported operation: {node['op']}")

    to_return = dict()
    to_return['query'] = translate_node(cql_dict)
    return to_return


INDEX_BODY = {
    "mappings": {
        "properties": {
            "id": {"type": "keyword"},
            "geometry": {"type": "geo_shape"},
            "properties": {
                "type": "object",
                "properties": {
                    "datetime": {"type": "date"},
                    "published": {"type": "date"},
                    "updated": {"type": "date"},
                    "start_datetime": {"type": "date"},
                    "end_datetime": {"type": "date"},
                    "processing:facility": {"type": "keyword"},
                    "eo:cloud_cover": {"type": "double"},
                    "sat:relative_orbit": {"type": "integer"},
                    "sat:absolute_orbit": {"type": "integer"},
                    "processing:level": {"type": "keyword"},
                    "constellation": {"type": "keyword"},
                    "instruments": {"type": "keyword"},
                    "platform": {"type": "keyword"},
                    "s2:product_type": {"type": "keyword"},
                    "expires": {"type": "date"}
                },
                # "assets": {
                #     "type": "object",
                #     "properties": {
                #         "product": {
                #             "type": "object",
                #             "properties": {
                #                 "href": {"type": "keyword"},
                #                 "type": {"type": "keyword"},
                #                 "file:size": {"type": "long"},
                #                 "file:checksum": {"type": "keyword"}
                #             }
                #         }
                #     }
                # }
            }
        }
    }
}


class CatalogItem:
    def __init__(self):
        self.content: any = None


class StorageError(Exception):
    pass


class S3Storage:

    def __init__(self):
        self.__bucket_name = CopsiConfiguration.ConfigurationHandler().get_s3_bucket()
        self.__endpoint = "https://s3.gra.io.cloud.ovh.net/"

    def __get_index_from_href(self, path):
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
        logger.debug(f"Download eel prodotto con key: {key}")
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

    def load_str_document(self, href: str) -> str | None:
        s3 = self.__get_client()
        key = self.__get_index_from_href(href)
        print(f"----Chiave per download: {key}")
        try:
            response = s3.get_object(Bucket=self.__bucket_name, Key=key)
        except Exception as ex:
            if str(type(ex)) == "<class 'botocore.errorfactory.NoSuchKey'>":
                return None
            else:
                raise StorageError(ex)
        if response['ResponseMetadata']['HTTPStatusCode'] != 200:
            print(f"Error during download: http cose = {response['ResponseMetadata']['HTTPStatusCode']}")
            raise StorageError(f"Error during download: http cose = {response['ResponseMetadata']['HTTPStatusCode']}")
        # content = str()
        # print(response['Body'])
        # for line in response['Body']:
        #     content += line
        content = response['Body'].read().decode('utf-8')
        print(f"Read json {content}")
        return content

    def save_product(self, document: str, file_name: str = None) -> str:
        # file_contents = read_large_file_into_buffer(document)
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
        # response = s3.put_object(
        #     Body=file_contents, Bucket=self.bucket_name,
        #     Key=key)
        # if response['ResponseMetadata']['HTTPStatusCode'] != 200:
        #     print(f"Error during upload: http cose = {response['ResponseMetadata']['HTTPStatusCode']}")
        #     raise StorageError(f"Error during upload: http cose = {response['ResponseMetadata']['HTTPStatusCode']}")
        return key

    def load_product(self, key: str, destination: str) -> None:
        logger.debug("No!!!!!!!!!!!!!!!!!!!")
        s3 = self.__get_client()
        s3.download_file(self.__bucket_name, key, destination)
        # product = s3.get_object(Bucket=self.__bucket_name, Key=key)
        # print(product['Body'])

    def save_index(self, document: str, href: str, from_file=False) -> None:
        if from_file:
            file_contents = read_large_file_into_buffer(document)
        else:
            file_contents = document
        s3 = self.__get_client()
        key = self.__get_index_from_href(href)
        response = s3.put_object(
            Body=file_contents, Bucket=self.__bucket_name,
            Key=key)
        if response['ResponseMetadata']['HTTPStatusCode'] != 200:
            print(f"Error during upload: http cose = {response['ResponseMetadata']['HTTPStatusCode']}")
            raise StorageError(f"Error during upload: http cose = {response['ResponseMetadata']['HTTPStatusCode']}")


class ESIndexer:
    def __init__(self):
        self.__index_name = 'eup_index'
        self.__es = Elasticsearch(hosts=[{'host': '127.0.0.1', 'port': 9400, 'scheme': 'http'}])
        # self.__es = Elasticsearch(hosts=[{'host': '192.168.1.94', 'port': 9200, 'scheme': 'http'}])
        logger.debug("*************************************************+ COSTRUTTORE DELL'INDICIZZATORE")
        if not self.__es.indices.exists(index=self.__index_name):
            logger.debug("*************************************************+ CREAZIONE NUOVO INDICE")
            self.__es.indices.create(index=self.__index_name, body=INDEX_BODY)

    def index(self, document_data: dict) -> bool:
        """
        Create an index of a document, if it doesn't exist
        @param document_data: The data to index
        @return: True if the document was already indexed, False otherwise
        """
        response = None
        indexed = self.already_indexed(document_data['id'])
        if not indexed:
            response = self.__es.index(index=self.__index_name, id=document_data['id'], document=document_data)
        # print(response)
        time.sleep(0.5)
        return indexed

    def already_indexed(self, _id: str) -> bool:
        response = self.__es.exists(index=self.__index_name, id=_id)
        return response.body

    def __sorting_to_es(self, sorting: list[list[str, SORTING_ORDER]]):
        sorting_list = list()
        for sort_param in sorting:
            sorting_list.append({sort_param[0]: {"order": "asc" if sort_param[1] == SORTING_ORDER.ASCENDING else "desc"}})
        return sorting_list

    def search(self,
               search_parameters: dict,
               order_by: list[list[str, SORTING_ORDER]] = None,
               skip=0,
               offset=10
               ) -> List[CatalogItem]:
        es_query = cql2_dict_to_es(search_parameters)
        es_query['from'] = skip
        es_query['size'] = offset
        if order_by is not None:
            es_query['sort'] = self.__sorting_to_es(order_by)

        print(f"""
----------------------------------------
{es_query}    
--------------------------------------

""")
        search_response = self.__es.search(index=self.__index_name, body=es_query)
        return search_response


class S3StacIO(DefaultStacIO):
    def __init__(self, headers: dict[str, str] | None = None):
        super().__init__(headers)
        self.__storage = S3Storage()

    def read_text(self, source: Union[str, Link], *args: Any, **kwargs: Any) -> str:
        parsed = urlparse(source)
        print(f"LOAD WITH HREF {source}")
        if parsed.scheme == "s3":
            print(f"Load from S3")
            document = self.__storage.load_str_document(href=source)
            if document is None:
                raise DocumentNotFoundError()
            return document
        else:
            return super().read_text(source, *args, **kwargs)

    def write_text(
            self, dest: Union[str, Link], txt: str, *args: Any, **kwargs: Any
    ) -> None:
        # print("MY PERSONAL SAFE!!!!!!")
        parsed = urlparse(dest)
        if parsed.scheme == "s3":
            # print("Save to S3")
            self.__storage.save_index(href=dest, document=txt)
        else:
            super().write_text(dest, txt, *args, **kwargs)


class EUPItem(Item):
    def __init__(
            self,
            id: str,
            geometry: dict[str, Any] | None,
            bbox: list[float] | None,
            datetime: Datetime | None,
            properties: dict[str, Any],
            start_datetime: Datetime | None = None,
            end_datetime: Datetime | None = None,
            stac_extensions: list[str] | None = None,
            href: str | None = None,
            collection: str | Collection | None = None,
            extra_fields: dict[str, Any] | None = None,
            assets: dict[str, Asset] | None = None,
    ):
        super().__init__(id,
                         geometry,
                         bbox,
                         datetime,
                         properties,
                         start_datetime,
                         end_datetime,
                         stac_extensions,
                         href,
                         collection,
                         extra_fields,
                         assets)
        self.__indexer = ESIndexer()

    def save_object(
            self,
            include_self_link: bool = True,
            dest_href: str | None = None,
            stac_io: pystac.StacIO | None = None,
    ) -> None:
        # print("CUSTOM SAVE OBJECT")
        # print(type(stac_io))
        already_indexed = self.__indexer.index(self.to_dict())
        # if not already_indexed:
        super().save_object(include_self_link, dest_href, stac_io)


class EUPCatalog(Catalog):

    def __init__(
            self,
            id: str,
            description: str,
            title: str | None = None,
            stac_extensions: list[str] | None = None,
            extra_fields: dict[str, Any] | None = None,
            href: str | None = None,
            catalog_type: CatalogType = CatalogType.RELATIVE_PUBLISHED,
            strategy: HrefLayoutStrategy | None = None,
    ):
        super().__init__(id, description, title, stac_extensions, extra_fields, href, catalog_type, strategy)
        self.__indexer = ESIndexer()
        self.__product_storage = S3Storage()

    def save_product(self, document: str, file_name: str = None) -> str:
        key = self.__product_storage.save_product(document, file_name)
        return key

    def load_product(self, key: str, destination: str):
        self.__product_storage.load_product(key, destination)

    @dispatch()
    def save(self) -> None:
        super().save(stac_io=S3StacIO())

    @classmethod
    def from_file(cls: type[C], href: HREF) -> C:
        cat = super().from_file(href=href, stac_io=S3StacIO())
        return cast(EUPCatalog, cat)

    def load(self, _id: str) -> Item:
        return next(self.get_items(_id), None)

    def search(self,
               search_params: dict,
               sorting_parameters: list[list[str, SORTING_ORDER]] = None,
               skip: int = 0,
               offset: int = 10
               ) -> list:
        response = self.__indexer.search(search_parameters=search_params, order_by=sorting_parameters, skip=skip, offset=offset)
        # print(response)
        to_return = [res['_id'] for res in response['hits']['hits']]
        # print(to_return)
        return to_return
