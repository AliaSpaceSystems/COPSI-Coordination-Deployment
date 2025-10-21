from pathlib import Path

import boto3
import json
import logging
import os
import shutil
import subprocess
import threading
import uuid
import datetime
from typing import List, Tuple
from zipfile import ZipFile, ZIP_STORED
import xml.etree.ElementTree as ET

import time
from abc import ABC, abstractmethod
from threading import Thread
import smtplib

import requests

import CopsiConfiguration
import CopsiDataSource
from eup_catalog import EUPCatalog, DocumentNotFoundError, EUPItem

logger = logging.getLogger("copsi_be")

S3_BUCKET = CopsiConfiguration.ConfigurationHandler().get_s3_bucket()

class CatalogError(Exception):
    pass


class ServerError(Exception):
    pass


class ProductNotFoundError(Exception):
    pass


class InvalidLevelError(Exception):
    pass


class InvalidFragmentsError(Exception):
    pass


class HashCalculationError(Exception):
    pass


class StorageError(Exception):
    pass


def find_xml_files(directory, keywords):
    matching_files = []
    if not os.path.isdir(directory):
        raise ValueError(f"{directory} is not a valid directory.")
    for filename in os.listdir(directory):
        if filename.endswith('.xml'):
            if all(keyword in filename for keyword in keywords):
                matching_files.append(filename)
    return matching_files


def modify_dictionary(item: dict, product_folder: str, collection: str) -> dict:
    folder_name = os.path.basename(os.path.normpath(product_folder))
    product_folder = os.path.join(product_folder, folder_name)
    logger.debug(f"Product folder = {product_folder}")
    logger.debug(f"File xml trovati: {find_xml_files(product_folder, ['MTD'])}")
    saflop = os.path.join(product_folder, find_xml_files(product_folder, ['MTD'])[0])
    logger.debug(f"File found: {saflop}")
    saflop_tree = ET.parse(saflop)
    saflop_xml = saflop_tree.getroot()
    bbox = [float(x) for x in saflop_xml.findall(".//LOWER_CORNER")[0].text.split()]
    bbox.extend([float(x) for x in saflop_xml.findall(".//UPPER_CORNER")[0].text.split()])
    logger.debug(f"BBOX trovato: {bbox}")
    item['bbox'] = bbox
    item['collection'] = collection
    item['assets']['product']['href'] = item['assets']['product']['href'].replace("s3.gra.io.cloud.ovh.net/", "")
    return item


def ingest_to_catalog(url: str, item: dict):
    headers = {
        'Content-Type': 'application/json',
    }

    timeout = 300
    try:
        response = requests.post(url=url,
                                 headers=headers,
                                 verify=False,
                                 timeout=timeout,
                                 data=json.dumps(item))
        logger.debug(f"Response dal nuovo catalogo: {response}")
    except requests.ConnectionError as e:
        logger.error(f"----------------- Connection refused from new catalog: {str(e)}")
        raise CatalogError("Connection refused")
        # print(f"Connection refused: {str(e)}")
        return
    except requests.exceptions.ReadTimeout as e:
        logger.error(f"--------------------------- Client timeout from new catalog: {str(e)}")
        raise CatalogError(f"Client timeout from new catalog: {str(e)}")
        # print(f"Client timeout: {str(e)}")
        return
    finally:
        if response is not None:
            actual_url = response.history[0].url if response.history else response.url
            logger.debug(f"ACTUAL URL: {actual_url}")
            actual_headers = response.request.headers
            logger.debug(f"ACTUAL HEADERS {actual_headers}")
            debug_curl_command = f'CURL FOR TESTING:\ncurl "{actual_url}"'
            for k, v in actual_headers.items():
                debug_curl_command += f' --header "{k}: {v}"'
            logger.debug(f'CURL FOR TESTING:\n{debug_curl_command}')
    if response.status_code != 200:
        logger.error(f"--------------------- Http error while calling new catalog: {response.status_code}: {response.text}")
        raise CatalogError(f"Http error: {response.status_code}")
        # print(f"Http error while calling new catalog: {response.status_code}: {response.text}")
        return


class DownloadableProduct:
    def __init__(self, name: str, datasource: str, _id: str = None, cache_dir=None):
        self.name = name
        self.datasource = datasource
        self.id = _id
        self._cache_dir = cache_dir

    def download(self, outdir: str):
        self._download_product(datasource=self.datasource, product_name=self.name, outdir=outdir)

    def __create_empty_search_request(self) -> dict:
        to_return = dict()
        to_return['datasources'] = list()
        to_return['attributeFilter'] = list()
        to_return['dateFilter'] = dict()
        to_return['dateFilter']['contentDate'] = None
        to_return['dateFilter']['publicationDate'] = None
        to_return['name'] = str()
        to_return['geoFilter'] = list()
        to_return['order'] = "PublicationDate"
        to_return['skip'] = 0
        to_return['sort'] = 'desc'
        to_return['top'] = 1
        to_return['session_id'] = uuid.uuid4()
        return to_return

    def get_packet_id(self, datasource: str, packet_name: str) -> str | None:
        request = self.__create_empty_search_request()
        request['datasources'].append(datasource)
        logger.debug(f"Nome di DS per la ricerca dell'ID: {packet_name}")
        if datasource != 'CDSE' and datasource != 'S2C PRIP ATOS' and datasource != 'S2A PRIP ATOS':
            request['name'] = f"{packet_name}.tar"
        else:
            request['name'] = f"{packet_name}"
        # if datasource != 'CDSE':
        #     request['filter'] = f"Name eq '{packet_name}'"
        # else:
        #     request['filter'] = f"Name eq '{os.path.splitext(packet_name)[0]}'"
        logger.debug(f"Richiesta per id: {request}")
        datasource_response = CopsiDataSource.search_for_products(filter_params=request, with_ql=False)
        logger.debug(f"Response for id search: {datasource_response}")
        if len(datasource_response['responses']) == 0:
            return None
        id = datasource_response['responses'][0]['response']['value'][0]['Id']
        return id

    def _download_product(self, datasource: str, product_name: str, outdir: str):
        logger.debug(f'Downloading product {product_name}')
        file_path = f"{outdir}{os.sep}{product_name}"
        if self._cache_dir and (chached_file := self.__load_from_cache(product_name)) is not None:
            shutil.copyfile(chached_file, file_path)
        else:
            if self.id is None:
                logger.debug(f"Prodotto senza id: {self.name}")
                self.id = self.get_packet_id(datasource=self.datasource, packet_name=self.name)
                if self.id is None:
                    raise ProductNotFoundError(self.name)
                logger.debug(f"Trovato id: {self.id}")

            downloader = (CopsiDataSource.DataSourceConnectorAbstractFactory.getSourceConnectorFactory(
                datasource).getProductDownloader()).downloader(self.id)
            try:
                with open(file_path, 'wb') as f:
                    for chunk in downloader:
                        f.write(chunk)
                if os.path.getsize(file_path) == 0:
                    raise ProductNotFoundError(product_name)
                if self._cache_dir:
                    self.__save_to_cache(file_path, product_name)
            except CopsiDataSource.ServerError as err:
                raise ServerError(str(err))

    def __sorted_directory_listing_by_creation_time(self, directory: str):
        def get_creation_time(entry):
            return entry.stat().st_ctime

        with os.scandir(directory) as entries:
            sorted_entries = sorted(entries, key=get_creation_time)
            sorted_items = [entry.name for entry in sorted_entries]
        return sorted_items

    def __save_to_cache(self, file: str, product_name: str):
        if not os.path.exists(self._cache_dir):
            os.mkdir(self._cache_dir)
        else:
            cache_files = self.__sorted_directory_listing_by_creation_time(self._cache_dir)
            if len(cache_files) == 10:
                os.remove(os.path.join(self._cache_dir, cache_files[0]))
        try:
            shutil.copyfile(file, os.path.join(self._cache_dir, product_name))
        except Exception:
            pass

    def __load_from_cache(self, file_name: str) -> str | None:
        if os.path.exists(os.path.join(self._cache_dir, file_name)):
            logger.debug(f"Loading {file_name} from cache: file: {os.path.join(self._cache_dir, file_name)}")
            return os.path.join(self._cache_dir, file_name)
        else:
            return None


class Fragment(DownloadableProduct, ABC):
    def __init__(self, name: str, datasource: str, _id: str, cache_dir=None):
        DownloadableProduct.__init__(self, datasource=datasource, name=name, cache_dir=cache_dir)
        self.id = _id

    def __str__(self):
        return f'Id: {self.id}\nName: {self.name}'


class Granulo(Fragment):
    pass


class L0Granulo(Granulo):
    pass


class L1AGranulo(Granulo):
    pass


class L1BGranulo(Granulo):
    pass


class Tile(Fragment, ABC):
    def __init__(self, name: str, datasource: str, _id: str, cache_dir: str = None):
        ABC.__init__(self)
        Fragment.__init__(self, name=name, _id=_id, datasource=datasource, cache_dir=cache_dir)
        self.__tci = self.__get_tci()

    def download(self, outdir: str):
        Fragment.download(self, outdir=outdir)
        tci_id = self.get_packet_id(packet_name=self.__tci, datasource=self.datasource)
        self._download_product(datasource=self.datasource, product_name=self.__tci, outdir=outdir)

    def __get_tci(self) -> str:
        tci = self.name
        tci = list(tci)
        tci[17:19] = 'TC'
        tci[-3:] = 'jp2'
        return "".join(tci)

    def __str__(self):
        desc = f"Id: {self.id}\nName: {self.name}\nTCI: {self.__tci}"
        return desc


class L1CTile(Tile):
    pass


class L2ATile(Tile):
    pass


class FragmentGroupFactory:
    @staticmethod
    def get_fragment_group(fragments: list[tuple[str, str], ...], datasource: str, cache_dir: str = None) -> tuple[
        list[Fragment], str, str, str]:
        """
        :param datasource:
        :param cache_dir:
        :param fragments: A tuple containing the couples id, name of the fragments
        :return:
        """
        to_return = list()
        sentinel, level, fragment_head_string = None, None, None
        for fragment in fragments:
            current_sentinel, current_level, current_fragment_head_string = FragmentGroupFactory.getFragmentType(
                fragment[1])
            if sentinel is None and level is None:
                sentinel = current_sentinel
                level = current_level
                fragment_head_string = current_fragment_head_string
            elif fragment_head_string != current_fragment_head_string:
                raise ValueError("Fragments are not of the same type")
            to_return.append(FragmentGroupFactory.__instantiate_fragment(_id=fragment[0], name=fragment[1], level=level,
                                                                         datasource=datasource, cache_dir=cache_dir))
        return to_return, sentinel, level, fragment_head_string

    @staticmethod
    def __instantiate_fragment(_id: str, name: str, level: str, datasource: str,
                               cache_dir: str = None) -> Fragment | None:
        if level == 'L0':
            return L0Granulo(name=name, _id=_id, datasource=datasource, cache_dir=cache_dir)
        elif level == 'L1A':
            return L1AGranulo(name=name, _id=_id, datasource=datasource, cache_dir=cache_dir)
        elif level == 'L1B':
            return L1BGranulo(name=name, _id=_id, datasource=datasource, cache_dir=cache_dir)
        elif level == 'L1C':
            return L1CTile(name=name, _id=_id, datasource=datasource, cache_dir=cache_dir)
        elif level == 'L2A':
            return L2ATile(name=name, _id=_id, datasource=datasource, cache_dir=cache_dir)
        else:
            raise InvalidLevelError(level)

    @staticmethod
    def getFragmentType(fragmentName: str) -> tuple[str, str, str]:
        level = fragmentName[13:16]
        if level[-1] == '_':
            level = level[:-1]
        sentinel = fragmentName[:3]
        head_string = fragmentName[:40]
        return sentinel, level, head_string


class DataStrip(DownloadableProduct):
    def __init__(self,
                 name: str,
                 datasource: str,
                 fragments: list[tuple[str, str], ...],
                 cache_dir: str = None
                ):

        DownloadableProduct.__init__(self, name=name, datasource=datasource, cache_dir=cache_dir)

        self.__sentinel, self.__level, ds_head_name = FragmentGroupFactory.getFragmentType(self.name)
        self.fragments, sentinel, level, head_string = FragmentGroupFactory.get_fragment_group(fragments=fragments,
                                                                                               datasource=datasource,
                                                                                               cache_dir=cache_dir)

    def download(self, outdir: str):
        DownloadableProduct.download(self, outdir=outdir)
        for count, fragment in enumerate(self.fragments):
            try:
                fragment.download(outdir=outdir)
                logger.debug(f" - {count} of {len(self.fragments)}")
            except ServerError as err:
                logger.warning(
                    f"Cannot download packet. Server answered with the following http error code: {str(err)}")
                continue
            except ProductNotFoundError:
                logger.warning(
                    f"Cannot download packet. Packet not found")
                continue
            extension = os.path.splitext(os.path.join(outdir, fragment.name))[1]
            logger.debug(f"Estensione letta {extension}")
            if extension != '.tar':
                os.rename(os.path.join(outdir, fragment.name),
                          os.path.join(outdir, fragment.name + '.tar'))
                logger.debug(f"File creato: {outdir, fragment.name + '.tar'}")

    def __str__(self):
        desc = f"Datasource: {self.datasource}\nSentinel: {self.__sentinel}\nLevel: {self.__level}\nHead name = {self.name}\n\n-----Fragments-----\n\n"
        for fragment in self.fragments:
            desc += f'{str(fragment)}\n\n'
        return desc


class AOIDatastrip(DataStrip):
    def __init__(self,
                 name: str,
                 datasource: str,
                 fragments: list[tuple[str, str], ...],
                 process_id: str = None,
                 start_date: str = None,
                 end_date: str = None,
                 aoi_name: str = None,
                 aoi: str = None,
                 cache_dir: str = None):

        DataStrip.__init__(self, name=name, datasource=datasource, fragments=fragments, cache_dir=cache_dir)

        self.start_date = start_date
        self.end_date = end_date
        self.aoi_name = aoi_name
        self.aoi = aoi
        self.process_id = process_id if process_id is not None else uuid.uuid4()

        self.__sentinel, self.__level, ds_head_name = FragmentGroupFactory.getFragmentType(self.name)
        self.fragments, sentinel, level, head_string = FragmentGroupFactory.get_fragment_group(fragments=fragments,
                                                                                               datasource=datasource,
                                                                                               cache_dir=cache_dir)


class S2EUPLauncherInterface(ABC):
    def __init__(self):
        ABC.__init__(self)

    @abstractmethod
    def execute(self, datastrips: List[DataStrip], durability: int) -> None:
        pass

    def _download_product(self, datasource: str, product_id: str, product_name: str):
        pass


class MetaDataReader:
    def __init__(self, remote_base_path: str, generator_name):
        self.__remote_base_path = remote_base_path
        self.__generator_name = generator_name

    @staticmethod
    def __parseMetaDataFiles(datastrip: str,
                             saflop: str,
                             manifest: str) -> Tuple[dict, list]:
        to_return = dict()

        ds_tree = ET.parse(datastrip)
        datastrip_xml = ds_tree.getroot()

        saflop_tree = ET.parse(saflop)
        saflop_xml = saflop_tree.getroot()

        manifest_tree = ET.parse(manifest)
        manifest_xml = manifest_tree.getroot()

        to_return['datetime'] = saflop_xml.findall(".//PRODUCT_START_TIME")[0].text

        to_return['start_datetime'] = saflop_xml.findall(".//PRODUCT_START_TIME")[0].text
        to_return['end_datetime'] = saflop_xml.findall(".//PRODUCT_STOP_TIME")[0].text
        to_return['eo:cloud_cover'] = float(saflop_xml.findall(".//Cloud_Coverage_Assessment")[0].text)

        to_return['sat:absolute_orbit'] = float(
            manifest_xml.findall(".//{http://www.esa.int/safe/sentinel/1.1}orbitNumber")[0].text)
        to_return['sat:relative_orbit'] = float(
            manifest_xml.findall(".//{http://www.esa.int/safe/sentinel/1.1}relativeOrbitNumber")[0].text)
        processing_level = saflop_xml.findall(".//PROCESSING_LEVEL")[0].text
        logger.debug(f"Livello letto da FILE: {processing_level}")
        if processing_level[-1].isdigit():
            to_return['processing:level'] = f"L{processing_level[-1]}"
            # to_return['s2:product_type'] = f'MSI_L{processing_level[-1]}___'
        else:
            to_return['processing:level'] = f"L{processing_level[-2]}"
            # to_return['s2:product_type'] = f'MSI_L{processing_level[-2]}{processing_level[-1]}___'
        to_return['s2:product_type'] = saflop_xml.findall(".//PRODUCT_TYPE")[0].text
        to_return['constellation'] = datastrip_xml.findall(".//SPACECRAFT_NAME")[0].text[:-1].lower()
        to_return['platform'] = datastrip_xml.findall(".//SPACECRAFT_NAME")[0].text.lower()
        bbox = [float(x) for x in saflop_xml.findall(".//LOWER_CORNER")[0].text.split()]
        bbox.extend([float(x) for x in saflop_xml.findall(".//UPPER_CORNER")[0].text.split()])
        logger.debug(f"BBOX trovato: {bbox}")

        return to_return, bbox

    @staticmethod
    def __create_geometry(datastrip: str):
        ds_tree = ET.parse(datastrip)
        datastrip_xml = ds_tree.getroot()
        geometry_str = datastrip_xml.findall(".//EXT_POS_LIST")[0].text.strip()
        coordinates_list = geometry_str.split(' ')
        paired_list = []
        for i in range(0, len(coordinates_list), 2):
            pair = [float(coordinates_list[i + 1]), float(coordinates_list[i])]
            paired_list.append(pair)
        to_return = MetaDataReader.__construct_geo_list(paired_list)
        return to_return

    @staticmethod
    def __construct_geo_list(coordinates_couples: list[list[float, float]]) -> list[list[list[list[float, float]]]]:
        to_return = list()
        actual_header = None
        actual_polygon = list()
        for couple in coordinates_couples:
            actual_polygon.append(couple)
            if actual_header is None:
                actual_header = couple
            else:
                if couple == actual_header:
                    actual_header = None
                    polygon_container_list = list()
                    polygon_container_list.append(actual_polygon)
                    to_return.append(polygon_container_list)
                    actual_polygon = list()
        return to_return

    def __create_static_attributes(self, durability: int) -> dict:
        to_return = dict()
        now = datetime.datetime.utcnow()
        dt_string = now.isoformat(timespec='milliseconds') + 'Z'
        to_return['published'] = dt_string
        to_return['updated'] = dt_string
        expiration_date = now + datetime.timedelta(days=durability)
        to_return['expires'] = expiration_date.isoformat(timespec='milliseconds') + 'Z'
        to_return['processing:facility'] = self.__generator_name
        to_return['instruments'] = ["msi"]
        return to_return

    @staticmethod
    def __get_file_name(file_path: str, with_extensions: bool = True):
        base_name = os.path.basename(file_path)
        if with_extensions:
            return base_name
        else:
            while '.' in base_name and not os.path.isdir(base_name):
                base_name = os.path.splitext(base_name)[0]
            return base_name

    def __create_product(self, file_path: str):
        base_path = self.__remote_base_path + '/products/'
        file_name = MetaDataReader.__get_file_name(file_path)
        remote_path = base_path + file_name
        logger.debug("Lettura dimensione prodotto")
        file_size = os.path.getsize(file_path)
        logger.debug("Calcolo impronta prodotto")

        # Il calcolo della hash è demandato al sistema operativo in quanto con file molto grandi può esaurirsi
        # la memoria a disposizione di python
        result = subprocess.run(['sha256sum', file_path], capture_output=True, text=True)
        if result.stderr is not None and len(result.stderr) != 0:
            raise HashCalculationError(result.stderr)
        file_hash = result.stdout.split(' ')[0]

        logger.debug('Terminato calcolo impronta')
        to_return = dict()
        to_return['href'] = remote_path
        to_return['type'] = 'application/zip'
        to_return['file:size'] = file_size
        to_return['file:checksum'] = file_hash
        return to_return

    def __create_stac_item(self,
                           product_file: str,
                           datastrip: str,
                           saflop: str,
                           manifest: str,
                           durability: int
                           ):
        stac_item = dict()

        stac_item['stac_version'] = '1.0.0'

        extensions = ['https://stac-extensions.github.io/file/v2.1.0/schema.json',
                      'https://stac-extensions.github.io/sat/v1.0.0/schema.json',
                      'https://stac-extensions.github.io/processing/v1.0.0/schema.json',
                      'https://stac-extensions.github.io/eo/v1.1.0/schema.json',
                      'https://stac-extensions.github.io/timestamps/v1.1.0/schema.json',
                      'https://stac-extensions.github.io/sentinel-2/v1.0.0/schema.json']
        stac_item['stac_extensions'] = extensions

        stac_item['type'] = 'Feature'

        stac_item['id'] = self.__get_file_name(product_file, False)

        root_link = dict()
        root_link['href'] = '../catalog.json'
        root_link['rel'] = 'root'
        root_link['type'] = 'application/json'

        self_link = dict()
        self_link[
            'href'] = f'{self.__remote_base_path}/catalog/{self.__get_file_name(product_file)}/{self.__get_file_name(product_file)}.json'
        self_link['rel'] = 'self'
        self_link['type'] = 'application/json'

        parent_link = dict()
        parent_link['href'] = '../catalog.json'
        parent_link['rel'] = 'parent'
        parent_link['type'] = 'application/json'

        stac_item['links'] = list()

        stac_item['links'].append(root_link)
        stac_item['links'].append(self_link)
        stac_item['links'].append(parent_link)

        stac_item['geometry'] = dict()
        logger.debug('Lettura coordinate geografiche')
        coordinates = self.__create_geometry(saflop)
        logger.debug('Scrittura nello stac delle coordinate geografiche')
        if len(coordinates) == 1:
            stac_item['geometry']['type'] = 'Polygon'
            stac_item['geometry']['coordinates'] = self.__create_geometry(saflop)[0]
        else:
            stac_item['geometry']['type'] = 'MultiPolygon'
            stac_item['geometry']['coordinates'] = self.__create_geometry(saflop)

        properties_dict = self.__create_static_attributes(durability=durability)
        logger.debug("Parsing dei metadati")
        metadata, bbox = self.__parseMetaDataFiles(datastrip=datastrip,
                                                                      manifest=manifest,
                                                                      saflop=saflop)
        properties_dict = properties_dict | metadata
        logger.debug("Fine parsing dei metadati")
        stac_item['properties'] = properties_dict
        stac_item['bbox'] = bbox
        stac_item['collection'] = 'eup_products'
        stac_item['assets'] = dict()
        logger.debug("Creazione dati asset")
        stac_item['assets']['product'] = self.__create_product(product_file)
        logger.debug("Fine creazione dati asset")
        return stac_item

    def __create_json_metadata_file(self,
                                    datastrip_file,
                                    saflop_file,
                                    manifest_file,
                                    product_file,
                                    output_file,
                                    durability: int
                                    ) -> dict:
        stac_item = self.__create_stac_item(product_file=product_file,
                                            datastrip=datastrip_file,
                                            manifest=manifest_file,
                                            saflop=saflop_file,
                                            durability=durability)
        with open(output_file, 'w') as fp:
            json.dump(stac_item, fp, indent=8)
        return stac_item

    @staticmethod
    def find_xml_files(directory, keywords):
        matching_files = []
        if not os.path.isdir(directory):
            raise ValueError(f"{directory} is not a valid directory.")
        for filename in os.listdir(directory):
            if filename.endswith('.xml'):
                if all(keyword in filename for keyword in keywords):
                    matching_files.append(filename)
        return matching_files

    def parse(self,
              product_directory,
              output_file,
              product_file,
              durability
              ):
        try:
            datastrip_directory = os.path.join(product_directory,
                                               'DATASTRIP',
                                               [name for name in
                                                os.listdir(os.path.join(product_directory, 'DATASTRIP'))
                                                if os.path.isdir(os.path.join(product_directory, 'DATASTRIP', name))][
                                                   0])

            datastrip_file = os.path.join(datastrip_directory,
                                          self.find_xml_files(datastrip_directory, ['MTD', 'DS'])[0])
            logger.debug(f"Prima ricerca saflop nella directory: {product_directory}")
            saflop_file = os.path.join(product_directory, self.find_xml_files(product_directory, ['MTD'])[0])
            manifest_file = os.path.join(product_directory, 'manifest.safe')

            item_dict = self.__create_json_metadata_file(datastrip_file=datastrip_file,
                                                         product_file=product_file,
                                                         saflop_file=saflop_file,
                                                         manifest_file=manifest_file,
                                                         output_file=output_file,
                                                         durability=durability)
        except Exception as ex:
            logger.error(f"Error generating catalog packet. {type(ex)}: {str(ex)}")
            raise CatalogError("Error generating catalog packet.")
        return item_dict


class S2EUPLauncher(S2EUPLauncherInterface):
    def __init__(self, output_dir: str,
                 processor_directory: str,
                 processed_product_output_dir: str,
                 email_server: str,
                 user_email_address: str,
                 cache_directory=None
                 ):
        S2EUPLauncherInterface.__init__(self)
        self._output_dir = output_dir
        self.__processed_product_output_dir = processed_product_output_dir
        self.__processor_directory = processor_directory
        self.__user_email_address = user_email_address
        self.__email_server_config = CopsiConfiguration.ConfigurationHandler().read_email_server_configuration(
            email_server)
        self.__cache_directory = cache_directory

    def __register(self, item: dict, product_folder: str, collection: str) -> None:
        # item = modify_dictionary(item=item, product_folder=product_folder, collection=collection)
        # logger.debug(f"Stac json modificato: {item}")
        catalog_url = 'https://localhost:8080/collections/eup_products/items'
        ingest_to_catalog(url=catalog_url, item=item)
        logger.debug("-------------------- Item inserito nel nuovo catalogo")

    def execute(self, datastrips: List[DataStrip], durability: int) -> None:
        self._notify(recipient=self.__user_email_address, subject="Process started", body="The process has started.")
        for datastrip in datastrips:

            if not os.path.exists(self._output_dir):
                os.makedirs(self._output_dir)
            try:
                datastrip.download(outdir=self._output_dir)
                extension = os.path.splitext(os.path.join(self._output_dir, datastrip.name))[1]
                if extension != '.tar':
                    os.rename(os.path.join(self._output_dir, datastrip.name),
                              os.path.join(self._output_dir, datastrip.name + '.tar'))
            except CopsiDataSource.DataSourceError as err:
                logger.error(str(err))
                self._notify_error()
                self._log_process(error_code=-1, message=f'{type(err)}: {str(err)}', datastrip=datastrip)
                continue
            except Exception as err:
                self._notify_error()
                self._log_process(error_code=-2, message=f'{type(err)}: {str(err)}', datastrip=datastrip)
                logger.error(f"{type(err)}: {str(err)}")
                continue
            logger.debug("Packets downloaded")
            production_attempts = 1
            for _try in range(production_attempts):
                try:
                    generated_folders = self.__runProcessor(number_of_expected_output_packets=1)
                except Exception as ex:
                    logger.debug(f"{type(ex)}")
                    logger.debug(f"Process failed: {str(ex)}")
                    self._notify_error()
                    self._log_process(error_code=-3, message=f'{type(ex)}: {str(ex)}', datastrip=datastrip)
                    break
                if generated_folders is not None and len(generated_folders) == 1:
                    # for generated_folder in generated_folders:
                    try:
                        item_dict, product_file = self.__create_stac_packet(generated_folders[0], durability)
                        # self.__register_packet(item_dict, product_file)
                        try:
                            storage = S3Storage()
                            storage.save_product(product_file)
                            self.__register(item=item_dict, collection='eup_products', product_folder=generated_folders[0])
                        except Exception as e:
                            logger.debug(f"Errore in inserimento nel nuovo catalogo. {type(e)}: {str(e)}")
                            pass
                        except BaseException as e:
                            logger.debug(
                                f"Errore in inserimento nel nuovo catalogo. {type(e)}: {str(e)}")
                            pass
                        self._notify_success("link address")
                        eup_packet_id = Path(generated_folders[0]).stem
                        self._log_process(error_code=0, message='Packets successfully created', datastrip=datastrip, eup_packet_id=eup_packet_id)
                        self.handle_success(datastrip=datastrip)
                        break
                    except Exception as ex:
                        logger.error(f"Errore nell'archiviazione di un pacchetto: {type(ex)}: {str(ex)}")
                        self._notify_error()
                        self._log_process(error_code=-4, message=f'{type(ex)}: {str(ex)}', datastrip=datastrip)
                        break
                else:
                        # Se la produzione è fallita diamo un paio di secondi al processore prima di riprendere con il tentativo successivo
                        logger.debug(f"Produzione fallita al tentativo {_try + 1}")
                        self._log_process(error_code=-5, message=f'Product generation failed. Attempt number {_try + 1} of {production_attempts}', datastrip=datastrip)
                        # time.sleep(2)
            else:
                logger.debug("Process failed")
                self._notify_error()
                self._log_process(error_code=-6, message=f'Product generation failed. No more retries', datastrip=datastrip)
                self.handle_fault(datastrip=datastrip)

        logger.debug("Execution Ended")

    def handle_success(self, datastrip):
        pass

    def handle_fault(self, datastrip):
        pass

    def __register_packet(self, stac_item: dict, product: str):
        logger.debug("Registrazione stac item")
        remote_base_path = f's3://s3.gra.io.cloud.ovh.net/{S3_BUCKET}'
        try:
            catalog = EUPCatalog.from_file(href=f"{remote_base_path}/catalog/catalog.json")
        except DocumentNotFoundError:
            logger.error(f'Cannot find catalog {remote_base_path}/catalog/catalog.json')
            raise CatalogError(f'Cannot find catalog {remote_base_path}/catalog/catalog.json')
        logger.debug(catalog.stac_extensions)
        item = EUPItem.from_dict(stac_item)
        catalog.add_item(item)
        catalog.save()
        catalog.save_product(product)
        logger.debug("Item registrato su catalogo")

    def __create_stac_packet(self, packet_folder: str, durability: int):
        remote_base_path = f's3://{S3_BUCKET}'
        generator_name = 'COPSI EUP'
        folder_name = os.path.basename(os.path.normpath(packet_folder))
        product_directory = os.path.join(packet_folder, folder_name)
        product_file = os.path.join(packet_folder, folder_name + '.zip')
        logger.debug('Creazione file zip')
        with ZipFile(product_file, 'w', compression=ZIP_STORED) as myzip:
            directory_corrente = product_directory
            for root, dirs, files in os.walk(directory_corrente):
                for file in files:
                    file_path = os.path.join(root, file)
                    myzip.write(file_path, os.path.relpath(file_path, directory_corrente))
        logger.debug('Creazione file zip completata')
        output_file = os.path.join(packet_folder, folder_name + ".json")
        reader = MetaDataReader(remote_base_path=remote_base_path, generator_name=generator_name)
        item_dict = reader.parse(product_directory, output_file, product_file, durability)
        logger.debug(f"Json stac generato:\n{item_dict}")
        return item_dict, product_file

    def _log_process(self, message: str, error_code: int, datastrip: DataStrip = None, eup_packet_id: str = None):
        pass

    def _notify(self, recipient: str, subject: str, body: str, datastrip: DataStrip = None, status_code: int = None):
        logger.debug(f"Invio notifica a {recipient}")
        try:
            email_message = f"Subject:{subject}\n\n{body}"
            with smtplib.SMTP(self.__email_server_config['host'],
                              port=self.__email_server_config['port']) as connection:
                connection.starttls()
                connection.login(self.__email_server_config['username'], self.__email_server_config['password'])
                connection.sendmail(self.__email_server_config['username'], recipient, email_message)
        except Exception as ex:
            logger.error(f"ERROR SENDING EMAIL: str(ex)")

    def _notify_success(self, download_link: str, datastrip: DataStrip = None):
        email_subject = "Creation succeded"
        email_message = f"The Product you ordered was successfully created.\nYou can find it on your browser: http://57.128.82.244:4200/home"
        self._notify(self.__user_email_address, email_subject, email_message)

    def _notify_error(self, custom_message: str = None, datastrip: DataStrip = None):
        email_subject = "Creation error"
        email_message = f"It was not possible to generate the product you ordered"
        if custom_message is not None:
            email_message = custom_message
        self._notify(self.__user_email_address, email_subject, email_message)

    def __get_parameter_value(self, file_path, parameter_name):
        try:
            with open(file_path, 'r') as file:
                for line in file:
                    # Split the line into parameter and value
                    param, value = line.split('=', 1)
                    param = param.strip()
                    value = value.strip()

                    # Check if this is the parameter we are looking for
                    if param == parameter_name:
                        return value
            # If parameter is not found, raise an exception
            raise ValueError(f"Parameter '{parameter_name}' not found in the file.")
        except FileNotFoundError:
            raise FileNotFoundError(f"The file '{file_path}' does not exist.")
        except Exception as e:
            raise e

    def __empty_dir(self, folder: str):
        for filename in os.listdir(folder):
            file_path = os.path.join(folder, filename)
            try:
                if os.path.isfile(file_path) or os.path.islink(file_path):
                    os.unlink(file_path)
                elif os.path.isdir(file_path):
                    shutil.rmtree(file_path)
            except Exception as e:
                logger.error('Failed to delete %s. Reason: %s' % (file_path, e))

    def __clean_work(self, output_dir):
        self.__empty_dir(os.path.join(output_dir, "input"))
        self.__empty_dir(os.path.join(output_dir, "output"))
        if os.path.exists(os.path.join(output_dir, "workdir")):
            self.__empty_dir(os.path.join(output_dir, "workdir"))
        if os.path.exists(os.path.join(output_dir, "rejected")):
            self.__empty_dir(os.path.join(output_dir, "rejected"))
            shutil.rmtree(os.path.join(output_dir, "rejected"))

    def __zipdir(self, directory: str, zip_file: str):
        with ZipFile(zip_file, 'w') as zip_object:
            # Traverse all files in directory
            for folder_name, sub_folders, file_names in os.walk(directory):
                for filename in file_names:
                    # Create filepath of files in directory
                    file_path = os.path.join(folder_name, filename)
                    # Add files to zip file
                    zip_object.write(file_path, os.path.basename(file_path))

    def __check_process_result(self, base_path: str, rejected_path: str, number_of_dirs_to_wait: int,
                               number_of_input_files: int) -> list | None:
        if os.path.exists(rejected_path) and len(os.listdir(rejected_path)) >= number_of_input_files:
            return None
        return os.listdir(base_path)


    def __runProcessor(self, number_of_expected_output_packets: int = 1) -> list[str]:
        environment_variables_file = os.path.join(self.__processor_directory, "env", "docker.env")
        input_base_directory = self.__get_parameter_value(environment_variables_file, "BASE_DOWNLOAD_PATH")
        input_directory = os.path.join(input_base_directory, "eup", "input")

        output_folders = list()
        # Move files into input directory
        allfiles = os.listdir(self._output_dir)
        # iterate on all files to move them to destination folder

        for f in allfiles:
            src_path = os.path.join(self._output_dir, f)
            dst_path = os.path.join(input_directory, f)
            os.rename(src_path, dst_path)

        res = []
        for (dir_path, dir_names, file_names) in os.walk(input_directory):
            res.extend(file_names)
        logger.debug(f'File presenti nella directory di input: {len(res)} ->{res}')

        process_executable_file = os.path.join(self.__processor_directory, "startup.sh")
        logger.debug("EUP process starts!")
        subprocess.run([process_executable_file], cwd=self.__processor_directory)
        output_dir = os.path.join(input_base_directory, "eup", "output")
        rejected_dir = os.path.join(input_base_directory, "eup", "rejected")

        generated_directories_names = self.__check_process_result(output_dir,
                                                                  rejected_dir,
                                                                  number_of_expected_output_packets,
                                                                  len(allfiles) - 1)
        logger.debug("EUP process ends!")
        if generated_directories_names is None or len(generated_directories_names) == 0:
            logger.debug("Prodotti non generati!!!!")
            self.__clean_work(os.path.join(input_base_directory, "eup"))
            self.__empty_dir(self._output_dir)
            return None
        for generated_directory_name in generated_directories_names:
            logger.debug(f"Elaborazione {generated_directory_name}")
            generated_directory = os.path.join(output_dir, generated_directory_name)
            logger.debug(f"Full directory path: {generated_directory}")
            if not os.path.exists(self.__processed_product_output_dir):
                logger.debug(f"Creazione directory output mancante {self.__processed_product_output_dir}")
                os.mkdir(self.__processed_product_output_dir)
            output_folder = os.path.join(self.__processed_product_output_dir, generated_directory_name)
            logger.debug(f"Output folder: {output_folder}")
            if not os.path.exists(output_folder):
                logger.debug(f"Creazione directory perché mancante: {output_folder}")
                os.makedirs(output_folder)
            else:
                logger.debug("Rimozione vecchia directory e ricreazione")
                shutil.rmtree(output_folder)
                os.makedirs(output_folder)
            output_folders.append(output_folder)
            logger.debug(
                f"Copia file da {generated_directory} a {os.path.join(output_folder, generated_directory_name)}")
            shutil.move(generated_directory, os.path.join(output_folder, generated_directory_name))
        logger.debug("Pulizia directory eup")
        self.__clean_work(os.path.join(input_base_directory, "eup"))
        self.__empty_dir(self._output_dir)
        logger.debug(f"Restituzione directory: {output_folder}")
        return output_folders


class S2EUPProcessLauncher(S2EUPLauncher):
    """
    Launcher specializzato per la scrittura dei risultati di database di log al posto dell'invio della email
    """

    def handle_success(self, datastrip):
        CopsiConfiguration.ConfigurationHandler().delete_postponed_process(datastrip.process_id)

    def handle_fault(self, datastrip: AOIDatastrip):
        CopsiConfiguration.ConfigurationHandler().add_postponed_process(process_id=datastrip.process_id,
                                                                        datasource=datastrip.datasource,
                                                                        datastrip_id=datastrip.name,
                                                                        aoi_name=datastrip.aoi_name,
                                                                        date_end=datastrip.end_date,
                                                                        date_start=datastrip.start_date,
                                                                        aoi=[datastrip.aoi],  # Viene trasformato in multipoligono in quanto è lo standard per i processi EUP postposti
                                                                        force_execution=False
                                                                        )

    def _log_process(self, message: str, error_code: int, datastrip: AOIDatastrip = None, eup_packet_id: str = None):
        CopsiConfiguration.ConfigurationHandler().log_aoi(status_code=error_code,
                                                          status_message=message,
                                                          datastrip_id=datastrip.name if datastrip is not None else '',
                                                          aoi_name=datastrip.aoi_name if datastrip is not None else '',
                                                          date_end=datastrip.end_date if datastrip is not None else '',
                                                          date_start=datastrip.start_date if datastrip is not None else '',
                                                          datasource=datastrip.datasource if datastrip is not None else '',
                                                          aoi=datastrip.aoi if datastrip is not None else '',
                                                          process_id=datastrip.process_id if datastrip is not None else '',
                                                          eup_packet_id=eup_packet_id
                                                          )

    def _notify(self, recipient: str, subject: str, body: str, datastrip: DataStrip = None, status_code: int = None):
        logger.debug("Dummy notifier!")

    def _notify_success(self, download_link: str, datastrip_id: str = None):
        email_subject = "Creation succeded"
        email_message = f"Ok"
        self._notify("database log", email_subject, email_message, datastrip_id, 10)

    def _notify_error(self, custom_message: str = None, datastrip_id: str = None):
        email_subject = "Creation error"
        email_message = f"Ko"
        if custom_message is not None:
            email_message = custom_message
        self._notify("database log", email_subject, email_message, datastrip_id, 9)


class S2EUPThread(Thread):
    def __init__(self,
                 datastrips: List[DataStrip],
                 launcher: S2EUPLauncherInterface,
                 durability: int):
        self.__launcher = launcher
        self.__datastrips = datastrips
        self.__durability = durability
        Thread.__init__(self)

    def run(self):
        self.__launcher.execute(datastrips=self.__datastrips, durability=self.__durability)


class QueueFullException(Exception):
    pass


class ThreadQueueExecutor(Thread):
    _number_of_threads = 0
    _my_threads = list()
    _running_threads = set()

    def __init__(self, max_threads=100, max_active_threads=1):
        self._lock = threading.Lock()
        self.max_active_threads = max_active_threads
        self.__max_threads = max_threads
        Thread.__init__(self)

    def submit(self, thread: Thread):
        with self._lock:
            if self._number_of_threads == self.__max_threads:
                raise QueueFullException()
            self._my_threads.append(thread)
            self._number_of_threads += 1
            logger.debug(f"Added thread to the queue")
            if not self.is_alive():
                self.start()

    def run(self):
        while True:
            time.sleep(5)
            with self._lock:
                to_remove = []
                logger.debug(f"Numero di thread attivi: {len(self._running_threads)}")
                logger.debug(f"Numero di thread dormienti: {len(self._my_threads)}")
                for thread in self._running_threads:
                    if not thread.is_alive():
                        to_remove.append(thread)
                for thread in to_remove:
                    logger.debug("Eliminazione thread")
                    self._running_threads.remove(thread)
                    self._number_of_threads -= 1
                running_threads_number = len(self._running_threads)
                for _ in range(0, self.max_active_threads - running_threads_number):
                    try:
                        to_activate = self._my_threads.pop(0)
                    except IndexError:
                        break
                    logger.debug("Avvio nuovo thread")
                    to_activate.start()
                    self._running_threads.add(to_activate)
                if self._number_of_threads == 0:
                    logger.debug("Threads finiti")
                    break


class S3Storage:

    def __init__(self):
        self.__bucket_name = S3_BUCKET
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
            logger.error(f"Error during upload: {type(ex)}: {str(ex)} into bucket {self.__bucket_name}")
            raise StorageError(f"Error during upload: {type(ex)}: {str(ex)} into bucket {self.__bucket_name}")
        return key

    def load_product(self, key: str, destination: str) -> None:
        s3 = self.__get_client()
        s3.download_file(self.__bucket_name, key, destination)
        # product = s3.get_object(Bucket=self.__bucket_name, Key=key)
        # print(product['Body'])




class ThreadQueueExecutorDealer:
    __threadQueueExecutor: ThreadQueueExecutor = None
    _instance = None

    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._executor = ThreadQueueExecutorDealer(*args, **kwargs)
        return cls._instance

    def get_executor(self):
        if self.__threadQueueExecutor is None or not self.__threadQueueExecutor.is_alive():
            logger.debug("Creazione nuova coda")
            self.__threadQueueExecutor = ThreadQueueExecutor()
        return self.__threadQueueExecutor
