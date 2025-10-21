--
-- PostgreSQL database dump
--

\restrict vX9McwSXZVXPaFFr6OqM0a3Z7AYJdicBMIpmOy9EVJF2oBKIbOyP4RThLorMsDb

-- Dumped from database version 16.10 (Ubuntu 16.10-0ubuntu0.24.04.1)
-- Dumped by pg_dump version 16.10 (Ubuntu 16.10-0ubuntu0.24.04.1)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: aoi; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.aoi (
    name character varying,
    coordinates json
);


ALTER TABLE public.aoi OWNER TO postgres;

--
-- Name: aoi_log; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.aoi_log (
    "time" timestamp without time zone DEFAULT now(),
    datastrip_id character varying,
    datasource character varying,
    message character varying
);


ALTER TABLE public.aoi_log OWNER TO postgres;

--
-- Name: aoi_postponed_processes; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.aoi_postponed_processes (
    created_at timestamp without time zone DEFAULT now(),
    aoi json,
    datasource character varying,
    date_start character varying,
    date_end character varying,
    datastrip_id character varying,
    attempts integer DEFAULT 0,
    id integer NOT NULL,
    aoi_name character varying,
    process_id uuid,
    force_execution boolean,
    reason character varying
);


ALTER TABLE public.aoi_postponed_processes OWNER TO postgres;

--
-- Name: aoi_postponed_processes_id_seq; Type: SEQUENCE; Schema: public; Owner: postgres
--

CREATE SEQUENCE public.aoi_postponed_processes_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.aoi_postponed_processes_id_seq OWNER TO postgres;

--
-- Name: aoi_postponed_processes_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: postgres
--

ALTER SEQUENCE public.aoi_postponed_processes_id_seq OWNED BY public.aoi_postponed_processes.id;


--
-- Name: aoi_processes_log; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.aoi_processes_log (
    created_at timestamp without time zone DEFAULT now(),
    aoi json,
    aoi_name character varying,
    datasource character varying,
    date_start character varying,
    date_end character varying,
    datastrip_id character varying,
    status_code integer,
    status_message character varying,
    process character varying,
    eup_packet_id character varying
);


ALTER TABLE public.aoi_processes_log OWNER TO postgres;

--
-- Name: catalog_configuration; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.catalog_configuration (
    id character varying,
    description character varying,
    href character varying
);


ALTER TABLE public.catalog_configuration OWNER TO postgres;

--
-- Name: configuration; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.configuration (
    token_url character varying,
    authorization_url character varying,
    refresh_url character varying,
    certificates_url character varying
);


ALTER TABLE public.configuration OWNER TO postgres;

--
-- Name: datasource; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.datasource (
    id character varying NOT NULL,
    configuration jsonb,
    identification_server character varying,
    label character varying,
    has_ql boolean DEFAULT false NOT NULL
);


ALTER TABLE public.datasource OWNER TO postgres;

--
-- Name: datasource_sentinel; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.datasource_sentinel (
    datasource character varying,
    sentinel character varying
);


ALTER TABLE public.datasource_sentinel OWNER TO postgres;

--
-- Name: metadatasource_reference; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.metadatasource_reference (
    metadatasource character varying,
    datasource character varying
);


ALTER TABLE public.metadatasource_reference OWNER TO postgres;

--
-- Name: datasource_view; Type: VIEW; Schema: public; Owner: postgres
--

CREATE VIEW public.datasource_view AS
 SELECT DISTINCT d.id,
    d.configuration,
    d.identification_server,
    d.label,
        CASE
            WHEN (m.metadatasource IS NOT NULL) THEN true
            ELSE false
        END AS is_master,
        CASE
            WHEN (m2.datasource IS NOT NULL) THEN true
            ELSE false
        END AS is_slave,
    d.has_ql
   FROM ((public.datasource d
     LEFT JOIN public.metadatasource_reference m ON (((d.id)::text = (m.metadatasource)::text)))
     LEFT JOIN public.metadatasource_reference m2 ON (((d.id)::text = (m2.datasource)::text)));


ALTER VIEW public.datasource_view OWNER TO postgres;

--
-- Name: download_sessions; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.download_sessions (
    session_id character varying NOT NULL,
    auth_server character varying NOT NULL,
    access_token character varying NOT NULL,
    access_token_expiration integer NOT NULL,
    refresh_token character varying,
    refresh_token_expiration integer
);


ALTER TABLE public.download_sessions OWNER TO postgres;

--
-- Name: email_server_configuration; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.email_server_configuration (
    id character varying NOT NULL,
    configuration json NOT NULL
);


ALTER TABLE public.email_server_configuration OWNER TO postgres;

--
-- Name: identification_server; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.identification_server (
    id character varying NOT NULL,
    configuration jsonb,
    access_token character varying,
    refresh_token character varying,
    refresh_token_expiration integer,
    access_token_expiration integer
);


ALTER TABLE public.identification_server OWNER TO postgres;

--
-- Name: indexer_configuration; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.indexer_configuration (
    index_name character varying,
    hostname character varying,
    tcp_port integer,
    scheme character varying
);


ALTER TABLE public.indexer_configuration OWNER TO postgres;

--
-- Name: processor_configuration; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.processor_configuration (
    id character varying NOT NULL,
    configuration json NOT NULL
);


ALTER TABLE public.processor_configuration OWNER TO postgres;

--
-- Name: quick_look; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.quick_look (
    packet_id character(36) NOT NULL,
    image bytea,
    id integer NOT NULL,
    response_item integer NOT NULL
);


ALTER TABLE public.quick_look OWNER TO postgres;

--
-- Name: quick_look_id_seq; Type: SEQUENCE; Schema: public; Owner: postgres
--

CREATE SEQUENCE public.quick_look_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.quick_look_id_seq OWNER TO postgres;

--
-- Name: quick_look_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: postgres
--

ALTER SEQUENCE public.quick_look_id_seq OWNED BY public.quick_look.id;


--
-- Name: quick_look_response_item_seq; Type: SEQUENCE; Schema: public; Owner: postgres
--

CREATE SEQUENCE public.quick_look_response_item_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.quick_look_response_item_seq OWNER TO postgres;

--
-- Name: quick_look_response_item_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: postgres
--

ALTER SEQUENCE public.quick_look_response_item_seq OWNED BY public.quick_look.response_item;


--
-- Name: response; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.response (
    id integer NOT NULL,
    datasource character varying NOT NULL,
    json_response json,
    error character varying,
    error_code integer,
    total integer,
    session integer NOT NULL,
    "position" integer
);


ALTER TABLE public.response OWNER TO postgres;

--
-- Name: response_id_seq; Type: SEQUENCE; Schema: public; Owner: postgres
--

CREATE SEQUENCE public.response_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.response_id_seq OWNER TO postgres;

--
-- Name: response_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: postgres
--

ALTER SEQUENCE public.response_id_seq OWNED BY public.response.id;


--
-- Name: response_item; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.response_item (
    id integer NOT NULL,
    body json,
    "position" integer,
    response integer NOT NULL
);


ALTER TABLE public.response_item OWNER TO postgres;

--
-- Name: response_item_id_seq; Type: SEQUENCE; Schema: public; Owner: postgres
--

CREATE SEQUENCE public.response_item_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.response_item_id_seq OWNER TO postgres;

--
-- Name: response_item_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: postgres
--

ALTER SEQUENCE public.response_item_id_seq OWNED BY public.response_item.id;


--
-- Name: response_item_response_seq; Type: SEQUENCE; Schema: public; Owner: postgres
--

CREATE SEQUENCE public.response_item_response_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.response_item_response_seq OWNER TO postgres;

--
-- Name: response_item_response_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: postgres
--

ALTER SEQUENCE public.response_item_response_seq OWNED BY public.response_item.response;


--
-- Name: response_session_seq; Type: SEQUENCE; Schema: public; Owner: postgres
--

CREATE SEQUENCE public.response_session_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.response_session_seq OWNER TO postgres;

--
-- Name: response_session_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: postgres
--

ALTER SEQUENCE public.response_session_seq OWNED BY public.response.session;


--
-- Name: s3_configuration; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.s3_configuration (
    bucket_name character varying,
    endpoint character varying,
    region_name character varying,
    aws_access_key_id character varying,
    aws_secret_access_key character varying
);


ALTER TABLE public.s3_configuration OWNER TO postgres;

--
-- Name: session; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.session (
    id integer NOT NULL,
    user_id character varying NOT NULL,
    error character varying,
    error_code integer,
    session_id character varying NOT NULL,
    request json
);


ALTER TABLE public.session OWNER TO postgres;

--
-- Name: session_id_seq; Type: SEQUENCE; Schema: public; Owner: postgres
--

CREATE SEQUENCE public.session_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.session_id_seq OWNER TO postgres;

--
-- Name: session_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: postgres
--

ALTER SEQUENCE public.session_id_seq OWNED BY public.session.id;


--
-- Name: users; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.users (
    id character(36) NOT NULL
);


ALTER TABLE public.users OWNER TO postgres;

--
-- Name: users_datasources; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.users_datasources (
    user_id character(36),
    datasource_id character varying
);


ALTER TABLE public.users_datasources OWNER TO postgres;

--
-- Name: aoi_postponed_processes id; Type: DEFAULT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.aoi_postponed_processes ALTER COLUMN id SET DEFAULT nextval('public.aoi_postponed_processes_id_seq'::regclass);


--
-- Name: quick_look id; Type: DEFAULT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.quick_look ALTER COLUMN id SET DEFAULT nextval('public.quick_look_id_seq'::regclass);


--
-- Name: quick_look response_item; Type: DEFAULT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.quick_look ALTER COLUMN response_item SET DEFAULT nextval('public.quick_look_response_item_seq'::regclass);


--
-- Name: response id; Type: DEFAULT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.response ALTER COLUMN id SET DEFAULT nextval('public.response_id_seq'::regclass);


--
-- Name: response session; Type: DEFAULT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.response ALTER COLUMN session SET DEFAULT nextval('public.response_session_seq'::regclass);


--
-- Name: response_item id; Type: DEFAULT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.response_item ALTER COLUMN id SET DEFAULT nextval('public.response_item_id_seq'::regclass);


--
-- Name: response_item response; Type: DEFAULT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.response_item ALTER COLUMN response SET DEFAULT nextval('public.response_item_response_seq'::regclass);


--
-- Name: session id; Type: DEFAULT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.session ALTER COLUMN id SET DEFAULT nextval('public.session_id_seq'::regclass);


--
-- Data for Name: aoi; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.aoi (name, coordinates) FROM stdin;
Adelaide2_C	[[[138.47167969, -34.80478292], [138.69687796, -34.80478292], [138.69687796, -34.99398618], [138.47167969, -34.99398618], [138.47167969, -34.80478292]]]
Adelaide2_E	[[[139.47167969, -34.80478292], [139.69687796, -34.80478292], [139.69687796, -34.99398618], [139.47167969, -34.99398618], [139.47167969, -34.80478292]]]
Adelaide2_W	[[[137.47167969, -34.80478292], [137.69687796, -34.80478292], [137.69687796, -34.99398618], [137.47167969, -34.99398618], [137.47167969, -34.80478292]]]
Alger2_C	[[[3.00476074, 36.80048817], [3.17502737, 36.80048817], [3.17502737, 36.65962344], [3.00476074, 36.65962344], [3.00476074, 36.80048817]]]
Alger2_E	[[[4.00476074, 36.80048817], [4.17502737, 36.80048817], [4.17502737, 36.65962344], [4.00476074, 36.65962344], [4.00476074, 36.80048817]]]
Alger2_W	[[[2.00476074, 36.80048817], [2.17502737, 36.80048817], [2.17502737, 36.65962344], [2.00476074, 36.65962344], [2.00476074, 36.80048817]]]
Astana2_C	[[[71.32873535, 51.23096776], [71.54844046, 51.23096776], [71.54844046, 51.11043338], [71.32873535, 51.11043338], [71.32873535, 51.23096776]]]
Astana2_E	[[[72.32873535, 51.23096776], [72.54844046, 51.23096776], [72.54844046, 51.11043338], [72.32873535, 51.11043338], [72.32873535, 51.23096776]]]
Astana2_W	[[[70.32873535, 51.23096776], [70.54844046, 51.23096776], [70.54844046, 51.11043338], [70.32873535, 51.11043338], [70.32873535, 51.23096776]]]
Athenes2_C	[[[23.6315918, 38.09565976], [23.86777639, 38.09565976], [23.86777639, 37.90521641], [23.6315918, 37.90521641], [23.6315918, 38.09565976]]]
Athenes2_E	[[[24.6315918, 38.09565976], [24.86777639, 38.09565976], [24.86777639, 37.90521641], [24.6315918, 37.90521641], [24.6315918, 38.09565976]]]
Athenes2_W	[[[22.6315918, 38.09565976], [22.86777639, 38.09565976], [22.86777639, 37.90521641], [22.6315918, 37.90521641], [22.6315918, 38.09565976]]]
Austin2_C	[[[-97.84973145, 30.37761432], [-97.6355195, 30.37761432], [-97.6355195, 30.18788869], [-97.84973145, 30.18788869], [-97.84973145, 30.37761432]]]
Austin2_E	[[[-96.84973145, 30.37761432], [-96.6355195, 30.37761432], [-96.6355195, 30.18788869], [-96.84973145, 30.18788869], [-96.84973145, 30.37761432]]]
Austin2_W	[[[-98.84973145, 30.37761432], [-98.6355195, 30.37761432], [-98.6355195, 30.18788869], [-98.84973145, 30.18788869], [-98.84973145, 30.37761432]]]
Aydin_C	[[[27.66357422, 37.97884504], [28.01511526, 37.97884504], [28.01511526, 37.70122434], [27.66357422, 37.70122434], [27.66357422, 37.97884504]]]
Aydin_E	[[[28.66357422, 37.97884504], [29.01511526, 37.97884504], [29.01511526, 37.70122434], [28.66357422, 37.70122434], [28.66357422, 37.97884504]]]
Aydin_W	[[[26.66357422, 37.97884504], [27.01511526, 37.97884504], [27.01511526, 37.70122434], [26.66357422, 37.70122434], [26.66357422, 37.97884504]]]
Baicheng2_C	[[[122.73376465, 45.66780527], [122.9314971, 45.66780527], [122.9314971, 45.52945585], [122.73376465, 45.52945585], [122.73376465, 45.66780527]]]
Baicheng2_E	[[[123.73376465, 45.66780527], [123.9314971, 45.66780527], [123.9314971, 45.52945585], [123.73376465, 45.52945585], [123.73376465, 45.66780527]]]
Baicheng2_W	[[[121.73376465, 45.66780527], [121.9314971, 45.66780527], [121.9314971, 45.52945585], [121.73376465, 45.52945585], [121.73376465, 45.66780527]]]
Bakersfield2_C	[[[-119.16320801, 35.44724606], [-118.93800974, 35.44724606], [-118.93800974, 35.25909406], [-119.16320801, 35.25909406], [-119.16320801, 35.44724606]]]
Bakersfield2_E	[[[-118.16320801, 35.44724606], [-117.93800974, 35.44724606], [-117.93800974, 35.25909406], [-118.16320801, 35.25909406], [-118.16320801, 35.44724606]]]
Bakersfield2_W	[[[-120.16320801, 35.44724606], [-119.93800974, 35.44724606], [-119.93800974, 35.25909406], [-120.16320801, 35.25909406], [-120.16320801, 35.44724606]]]
Bengbu2_C	[[[117.25158691, 32.99023556], [117.41636038, 32.99023556], [117.41636038, 32.85192148], [117.25158691, 32.85192148], [117.25158691, 32.99023556]]]
Bengbu2_E	[[[118.25158691, 32.99023556], [118.41636038, 32.99023556], [118.41636038, 32.85192148], [118.25158691, 32.85192148], [118.25158691, 32.99023556]]]
Bengbu2_W	[[[116.25158691, 32.99023556], [116.41636038, 32.99023556], [116.41636038, 32.85192148], [116.25158691, 32.85192148], [116.25158691, 32.99023556]]]
Beyrouth2_C	[[[35.46936035, 33.92057153], [35.61765432, 33.92057153], [35.61765432, 33.78373089], [35.46936035, 33.78373089], [35.46936035, 33.92057153]]]
Beyrouth2_E	[[[36.46936035, 33.92057153], [36.61765432, 33.92057153], [36.61765432, 33.78373089], [36.46936035, 33.78373089], [36.46936035, 33.92057153]]]
Beyrouth2_W	[[[34.46936035, 33.92057153], [34.61765432, 33.92057153], [34.61765432, 33.78373089], [34.46936035, 33.78373089], [34.46936035, 33.92057153]]]
Bordeaux_C	[[[-0.74707031, 44.94924927], [-0.35158396, 44.94924927], [-0.35158396, 44.66866813], [-0.74707031, 44.66866813], [-0.74707031, 44.94924927]]]
Bordeaux_E	[[[0.25292969, 44.94924927], [0.64841604, 44.94924927], [0.64841604, 44.66866813], [0.25292969, 44.66866813], [0.25292969, 44.94924927]]]
Bordeaux_W	[[[-1.74707031, 44.94924927], [-1.35158396, 44.94924927], [-1.35158396, 44.66866813], [-1.74707031, 44.66866813], [-1.74707031, 44.94924927]]]
Brisbane2_C	[[[152.96264648, -27.32297495], [153.17136526, -27.32297495], [153.17136526, -27.50825238], [152.96264648, -27.50825238], [152.96264648, -27.32297495]]]
Brisbane2_E	[[[153.96264648, -27.32297495], [154.17136526, -27.32297495], [154.17136526, -27.50825238], [153.96264648, -27.50825238], [153.96264648, -27.32297495]]]
Brisbane2_W	[[[151.96264648, -27.32297495], [152.17136526, -27.32297495], [152.17136526, -27.50825238], [151.96264648, -27.50825238], [151.96264648, -27.32297495]]]
BuenosAires2_C	[[[-58.61755371, -34.547287], [-58.44728708, -34.547287], [-58.44728708, -34.68741031], [-58.61755371, -34.68741031], [-58.61755371, -34.547287]]]
BuenosAires2_E	[[[-57.61755371, -34.547287], [-57.44728708, -34.547287], [-57.44728708, -34.68741031], [-57.61755371, -34.68741031], [-57.61755371, -34.547287]]]
BuenosAires2_W	[[[-59.61755371, -34.547287], [-59.44728708, -34.547287], [-59.44728708, -34.68741031], [-59.61755371, -34.68741031], [-59.61755371, -34.547287]]]
Canberra2_C	[[[149.02954102, -35.24561909], [149.20530081, -35.24561909], [149.20530081, -35.38903247], [149.02954102, -35.38903247], [149.02954102, -35.24561909]]]
Canberra2_E	[[[150.02954102, -35.24561909], [150.20530081, -35.24561909], [150.20530081, -35.38903247], [150.02954102, -35.38903247], [150.02954102, -35.24561909]]]
Canberra2_W	[[[148.02954102, -35.24561909], [148.20530081, -35.24561909], [148.20530081, -35.38903247], [148.02954102, -35.38903247], [148.02954102, -35.24561909]]]
Chinchilla_C	[[[150.48522949, -26.88777988], [150.79831839, -26.88777988], [150.79831839, -27.16667613], [150.48522949, -27.16667613], [150.48522949, -26.88777988]]]
Chinchilla_E	[[[151.48522949, -26.88777988], [151.79831839, -26.88777988], [151.79831839, -27.16667613], [151.48522949, -27.16667613], [151.48522949, -26.88777988]]]
Chinchilla_W	[[[149.48522949, -26.88777988], [149.79831839, -26.88777988], [149.79831839, -27.16667613], [149.48522949, -27.16667613], [149.48522949, -26.88777988]]]
Choshi_C	[[[140.63049316, 35.88459965], [140.97104788, 35.88459965], [140.97104788, 35.60820235], [140.63049316, 35.60820235], [140.63049316, 35.88459965]]]
Choshi_E	[[[141.63049316, 35.88459965], [141.97104788, 35.88459965], [141.97104788, 35.60820235], [141.63049316, 35.60820235], [141.63049316, 35.88459965]]]
Choshi_W	[[[139.63049316, 35.88459965], [139.97104788, 35.88459965], [139.97104788, 35.60820235], [139.63049316, 35.60820235], [139.63049316, 35.88459965]]]
Damas2_C	[[[36.19995117, 33.57343809], [36.3702178, 33.57343809], [36.3702178, 33.42687483], [36.19995117, 33.42687483], [36.19995117, 33.57343809]]]
Damas2_E	[[[37.19995117, 33.57343809], [37.3702178, 33.57343809], [37.3702178, 33.42687483], [37.19995117, 33.42687483], [37.19995117, 33.57343809]]]
Damas2_W	[[[35.19995117, 33.57343809], [35.3702178, 33.57343809], [35.3702178, 33.42687483], [35.19995117, 33.42687483], [35.19995117, 33.57343809]]]
Damman_C	[[[49.86694336, 26.47057302], [50.17453909, 26.47057302], [50.17453909, 26.19489593], [49.86694336, 26.19489593], [49.86694336, 26.47057302]]]
Damman_E	[[[50.86694336, 26.47057302], [51.17453909, 26.47057302], [51.17453909, 26.19489593], [50.86694336, 26.19489593], [50.86694336, 26.47057302]]]
Damman_W	[[[48.86694336, 26.47057302], [49.17453909, 26.47057302], [49.17453909, 26.19489593], [48.86694336, 26.19489593], [48.86694336, 26.47057302]]]
Denver2_C	[[[-105.1171875, 39.8928799], [-104.8810029, 39.8928799], [-104.8810029, 39.70720316], [-105.1171875, 39.70720316], [-105.1171875, 39.8928799]]]
Denver2_E	[[[-104.1171875, 39.8928799], [-103.8810029, 39.8928799], [-103.8810029, 39.70720316], [-104.1171875, 39.70720316], [-104.1171875, 39.8928799]]]
Denver2_W	[[[-106.1171875, 39.8928799], [-105.8810029, 39.8928799], [-105.8810029, 39.70720316], [-106.1171875, 39.70720316], [-106.1171875, 39.8928799]]]
Doha2_C	[[[51.37207031, 25.37877232], [51.58078909, 25.37877232], [51.58078909, 25.19004917], [51.37207031, 25.19004917], [51.37207031, 25.37877232]]]
Doha2_E	[[[52.37207031, 25.37877232], [52.58078909, 25.37877232], [52.58078909, 25.19004917], [52.37207031, 25.19004917], [52.37207031, 25.37877232]]]
Doha2_W	[[[50.37207031, 25.37877232], [50.58078909, 25.37877232], [50.58078909, 25.19004917], [50.37207031, 25.19004917], [50.37207031, 25.37877232]]]
Dubai2_C	[[[55.22277832, 25.30430376], [55.42600393, 25.30430376], [55.42600393, 25.11546483], [55.22277832, 25.11546483], [55.22277832, 25.30430376]]]
Dubai2_E	[[[56.22277832, 25.30430376], [56.42600393, 25.30430376], [56.42600393, 25.11546483], [56.22277832, 25.11546483], [56.22277832, 25.30430376]]]
Dubai2_W	[[[54.22277832, 25.30430376], [54.42600393, 25.30430376], [54.42600393, 25.11546483], [54.22277832, 25.11546483], [54.22277832, 25.30430376]]]
Ermoupoli_C	[[[24.75219727, 37.57941251], [25.10373831, 37.57941251], [25.10373831, 37.29592257], [24.75219727, 37.29592257], [24.75219727, 37.57941251]]]
Ermoupoli_E	[[[25.75219727, 37.57941251], [26.10373831, 37.57941251], [26.10373831, 37.29592257], [25.75219727, 37.29592257], [25.75219727, 37.57941251]]]
Ermoupoli_W	[[[23.75219727, 37.57941251], [24.10373831, 37.57941251], [24.10373831, 37.29592257], [23.75219727, 37.29592257], [23.75219727, 37.57941251]]]
Fes_C	[[[-5.19104004, 34.12090014], [-4.85048532, 34.12090014], [-4.85048532, 33.83850058], [-5.19104004, 33.83850058], [-5.19104004, 34.12090014]]]
Fes_E	[[[-4.19104004, 34.12090014], [-3.85048532, 34.12090014], [-3.85048532, 33.83850058], [-4.19104004, 33.83850058], [-4.19104004, 34.12090014]]]
Fes_W	[[[-6.19104004, 34.12090014], [-5.85048532, 34.12090014], [-5.85048532, 33.83850058], [-6.19104004, 33.83850058], [-6.19104004, 34.12090014]]]
Gaborone2_C	[[[25.82885742, -24.54712318], [25.98264456, -24.54712318], [25.98264456, -24.68693292], [25.82885742, -24.68693292], [25.82885742, -24.54712318]]]
Gaborone2_E	[[[26.82885742, -24.54712318], [26.98264456, -24.54712318], [26.98264456, -24.68693292], [26.82885742, -24.68693292], [26.82885742, -24.54712318]]]
Gaborone2_W	[[[24.82885742, -24.54712318], [24.98264456, -24.54712318], [24.98264456, -24.68693292], [24.82885742, -24.68693292], [24.82885742, -24.54712318]]]
Geneve_C	[[[6.01501465, 46.35071936], [6.42148733, 46.35071936], [6.42148733, 46.06943456], [6.01501465, 46.06943456], [6.01501465, 46.35071936]]]
Geneve_E	[[[7.01501465, 46.35071936], [7.42148733, 46.35071936], [7.42148733, 46.06943456], [7.01501465, 46.06943456], [7.01501465, 46.35071936]]]
Geneve_W	[[[5.01501465, 46.35071936], [5.42148733, 46.35071936], [5.42148733, 46.06943456], [5.01501465, 46.06943456], [5.01501465, 46.35071936]]]
Houston2_C	[[[-95.22399902, 29.72622232], [-95.00978708, 29.72622232], [-95.00978708, 29.54002746], [-95.22399902, 29.54002746], [-95.22399902, 29.72622232]]]
Houston2_E	[[[-94.22399902, 29.72622232], [-94.00978708, 29.72622232], [-94.00978708, 29.54002746], [-94.22399902, 29.54002746], [-94.22399902, 29.72622232]]]
Houston2_W	[[[-96.22399902, 29.72622232], [-96.00978708, 29.72622232], [-96.00978708, 29.54002746], [-96.22399902, 29.54002746], [-96.22399902, 29.72622232]]]
Huainan_C	[[[116.83959961, 32.80574473], [117.16367483, 32.80574473], [117.16367483, 32.53293877], [116.83959961, 32.53293877], [116.83959961, 32.80574473]]]
Huainan_E	[[[117.83959961, 32.80574473], [118.16367483, 32.80574473], [118.16367483, 32.53293877], [117.83959961, 32.53293877], [117.83959961, 32.80574473]]]
Huainan_W	[[[115.83959961, 32.80574473], [116.16367483, 32.80574473], [116.16367483, 32.53293877], [115.83959961, 32.53293877], [115.83959961, 32.80574473]]]
Izmir_C	[[[27.01538086, 38.55675715], [27.3669219, 38.55675715], [27.3669219, 38.28132992], [27.01538086, 38.28132992], [27.01538086, 38.55675715]]]
Izmir_E	[[[28.01538086, 38.55675715], [28.3669219, 38.55675715], [28.3669219, 38.28132992], [28.01538086, 38.28132992], [28.01538086, 38.55675715]]]
Izmir_W	[[[26.01538086, 38.55675715], [26.3669219, 38.55675715], [26.3669219, 38.28132992], [26.01538086, 38.28132992], [26.01538086, 38.55675715]]]
Johannesburg_C	[[[27.585, -26.351], [27.566, -25.969], [28.0197, -25.887], [28.059, -25.5296], [28.353, -25.576], [28.305, -26.3397], [27.585, -26.351]]]
Johannesburg_E	[[[28.585, -26.351], [28.566, -25.969], [29.0197, -25.887], [29.059, -25.5296], [29.353, -25.576], [29.305, -26.3397], [28.585, -26.351]]]
Johannesburg_W	[[[26.585, -26.351], [26.566, -25.969], [27.0197, -25.887], [27.059, -25.5296], [27.353, -25.576], [27.305, -26.3397], [26.585, -26.351]]]
Lamar_C	[[[-102.82653809, 38.27268854], [-102.46950388, 38.27268854], [-102.46950388, 37.98752128], [-102.82653809, 37.98752128], [-102.82653809, 38.27268854]]]
Lamar_E	[[[-101.82653809, 38.27268854], [-101.46950388, 38.27268854], [-101.46950388, 37.98752128], [-101.82653809, 37.98752128], [-101.82653809, 38.27268854]]]
Lamar_W	[[[-103.82653809, 38.27268854], [-103.46950388, 38.27268854], [-103.46950388, 37.98752128], [-103.82653809, 37.98752128], [-103.82653809, 38.27268854]]]
Las_Vegas2_C	[[[-115.27954102, 36.24427318], [-115.04335642, 36.24427318], [-115.04335642, 36.05799839], [-115.27954102, 36.05799839], [-115.27954102, 36.24427318]]]
Las_Vegas2_E	[[[-114.27954102, 36.24427318], [-114.04335642, 36.24427318], [-114.04335642, 36.05799839], [-114.27954102, 36.05799839], [-114.27954102, 36.24427318]]]
Las_Vegas2_W	[[[-116.27954102, 36.24427318], [-116.04335642, 36.24427318], [-116.04335642, 36.05799839], [-116.27954102, 36.05799839], [-116.27954102, 36.24427318]]]
Leon2_C	[[[-101.74438477, 21.20233749], [-101.59059763, 21.20233749], [-101.59059763, 21.05889089], [-101.74438477, 21.05889089], [-101.74438477, 21.20233749]]]
Leon2_E	[[[-100.74438477, 21.20233749], [-100.59059763, 21.20233749], [-100.59059763, 21.05889089], [-100.74438477, 21.05889089], [-100.74438477, 21.20233749]]]
Leon2_W	[[[-102.74438477, 21.20233749], [-102.59059763, 21.20233749], [-102.59059763, 21.05889089], [-102.74438477, 21.05889089], [-102.74438477, 21.20233749]]]
Lisbon_C	[[[-9.32739258, 38.88675714], [-8.97585154, 38.88675714], [-8.97585154, 38.61259509], [-9.32739258, 38.61259509], [-9.32739258, 38.88675714]]]
Lisbon_E	[[[-8.32739258, 38.88675714], [-7.97585154, 38.88675714], [-7.97585154, 38.61259509], [-8.32739258, 38.61259509], [-8.32739258, 38.88675714]]]
Lisbon_W	[[[-10.32739258, 38.88675714], [-9.97585154, 38.88675714], [-9.97585154, 38.61259509], [-10.32739258, 38.61259509], [-10.32739258, 38.88675714]]]
London2_C	[[[-0.23071289, 51.59413528], [0.07138968, 51.59413528], [0.07138968, 51.40607279], [-0.23071289, 51.40607279], [-0.23071289, 51.59413528]]]
London2_E	[[[0.76928711, 51.59413528], [1.07138968, 51.59413528], [1.07138968, 51.40607279], [0.76928711, 51.40607279], [0.76928711, 51.59413528]]]
London2_W	[[[-1.23071289, 51.59413528], [-0.92861032, 51.59413528], [-0.92861032, 51.40607279], [-1.23071289, 51.40607279], [-1.23071289, 51.59413528]]]
Los_Angeles2_C	[[[-118.30078125, 34.03445261], [-118.02065134, 34.03445261], [-118.02065134, 33.80199135], [-118.30078125, 33.80199135], [-118.30078125, 34.03445261]]]
Los_Angeles2_E	[[[-117.30078125, 34.03445261], [-117.02065134, 34.03445261], [-117.02065134, 33.80199135], [-117.30078125, 33.80199135], [-117.30078125, 34.03445261]]]
Los_Angeles2_W	[[[-119.30078125, 34.03445261], [-119.02065134, 34.03445261], [-119.02065134, 33.80199135], [-119.30078125, 33.80199135], [-119.30078125, 34.03445261]]]
Madrid2_C	[[[-3.7902832, 40.47620304], [-3.54311228, 40.47620304], [-3.54311228, 40.29211306], [-3.7902832, 40.29211306], [-3.7902832, 40.47620304]]]
Madrid2_E	[[[-2.7902832, 40.47620304], [-2.54311228, 40.47620304], [-2.54311228, 40.29211306], [-2.7902832, 40.29211306], [-2.7902832, 40.47620304]]]
Madrid2_W	[[[-4.7902832, 40.47620304], [-4.54311228, 40.47620304], [-4.54311228, 40.29211306], [-4.7902832, 40.29211306], [-4.7902832, 40.47620304]]]
Marrakech2_C	[[[-8.07495117, 31.66273291], [-7.95961618, 31.66273291], [-7.95961618, 31.56919373], [-8.07495117, 31.56919373], [-8.07495117, 31.66273291]]]
Marrakech2_E	[[[-7.07495117, 31.66273291], [-6.95961618, 31.66273291], [-6.95961618, 31.56919373], [-7.07495117, 31.56919373], [-7.07495117, 31.66273291]]]
Marrakech2_W	[[[-9.07495117, 31.66273291], [-8.95961618, 31.66273291], [-8.95961618, 31.56919373], [-9.07495117, 31.56919373], [-9.07495117, 31.66273291]]]
Marseille2_C	[[[5.32287598, 43.37311218], [5.5096221, 43.37311218], [5.5096221, 43.22921075], [5.32287598, 43.22921075], [5.32287598, 43.37311218]]]
Marseille2_E	[[[6.32287598, 43.37311218], [6.5096221, 43.37311218], [6.5096221, 43.22921075], [6.32287598, 43.22921075], [6.32287598, 43.37311218]]]
Marseille2_W	[[[4.32287598, 43.37311218], [4.5096221, 43.37311218], [4.5096221, 43.22921075], [4.32287598, 43.22921075], [4.32287598, 43.37311218]]]
Mascate_C	[[[58.26049805, 23.69986471], [58.56260061, 23.69986471], [58.56260061, 23.42294814], [58.26049805, 23.42294814], [58.26049805, 23.69986471]]]
Mascate_E	[[[59.26049805, 23.69986471], [59.56260061, 23.69986471], [59.56260061, 23.42294814], [59.26049805, 23.42294814], [59.26049805, 23.69986471]]]
Mascate_W	[[[57.26049805, 23.69986471], [57.56260061, 23.69986471], [57.56260061, 23.42294814], [57.26049805, 23.42294814], [57.26049805, 23.69986471]]]
Maseru2_C	[[[27.43835449, -29.2576485], [27.5811553, -29.2576485], [27.5811553, -29.38215638], [27.43835449, -29.38215638], [27.43835449, -29.2576485]]]
Maseru2_E	[[[28.43835449, -29.2576485], [28.5811553, -29.2576485], [28.5811553, -29.38215638], [28.43835449, -29.38215638], [28.43835449, -29.2576485]]]
Maseru2_W	[[[26.43835449, -29.2576485], [26.5811553, -29.2576485], [26.5811553, -29.38215638], [26.43835449, -29.38215638], [26.43835449, -29.2576485]]]
Matsumoto2_C	[[[137.87841797, 36.2531332], [138.05417776, 36.2531332], [138.05417776, 36.11126986], [137.87841797, 36.11126986], [137.87841797, 36.2531332]]]
Matsumoto2_E	[[[138.87841797, 36.2531332], [139.05417776, 36.2531332], [139.05417776, 36.11126986], [138.87841797, 36.11126986], [138.87841797, 36.2531332]]]
Matsumoto2_W	[[[136.87841797, 36.2531332], [137.05417776, 36.2531332], [137.05417776, 36.11126986], [136.87841797, 36.11126986], [136.87841797, 36.2531332]]]
Megara_C	[[[23.18115234, 38.15615697], [23.53818655, 38.15615697], [23.53818655, 37.87487033], [23.18115234, 37.87487033], [23.18115234, 38.15615697]]]
Megara_E	[[[24.18115234, 38.15615697], [24.53818655, 38.15615697], [24.53818655, 37.87487033], [24.18115234, 37.87487033], [24.18115234, 38.15615697]]]
Megara_W	[[[22.18115234, 38.15615697], [22.53818655, 38.15615697], [22.53818655, 37.87487033], [22.18115234, 37.87487033], [22.18115234, 38.15615697]]]
Molepole2_C	[[[25.44433594, -24.35710549], [25.57615042, -24.35710549], [25.57615042, -24.4271258], [25.44433594, -24.4271258], [25.44433594, -24.35710549]]]
Molepole2_E	[[[26.44433594, -24.35710549], [26.57615042, -24.35710549], [26.57615042, -24.4271258], [26.44433594, -24.4271258], [26.44433594, -24.35710549]]]
Molepole2_W	[[[24.44433594, -24.35710549], [24.57615042, -24.35710549], [24.57615042, -24.4271258], [24.44433594, -24.4271258], [24.44433594, -24.35710549]]]
Montpellier_C	[[[3.66943359, 43.72744459], [4.04844046, 43.72744459], [4.04844046, 43.45293447], [3.66943359, 43.45293447], [3.66943359, 43.72744459]]]
Montpellier_E	[[[4.66943359, 43.72744459], [5.04844046, 43.72744459], [5.04844046, 43.45293447], [4.66943359, 43.45293447], [4.66943359, 43.72744459]]]
Montpellier_W	[[[2.66943359, 43.72744459], [3.04844046, 43.72744459], [3.04844046, 43.45293447], [2.66943359, 43.45293447], [2.66943359, 43.72744459]]]
Nimes_C	[[[4.24072266, 43.95328204], [4.62522268, 43.95328204], [4.62522268, 43.67583361], [4.24072266, 43.67583361], [4.24072266, 43.95328204]]]
Nimes_E	[[[5.24072266, 43.95328204], [5.62522268, 43.95328204], [5.62522268, 43.67583361], [5.24072266, 43.67583361], [5.24072266, 43.95328204]]]
Nimes_W	[[[3.24072266, 43.95328204], [3.62522268, 43.95328204], [3.62522268, 43.67583361], [3.24072266, 43.67583361], [3.24072266, 43.95328204]]]
Okayama2_C	[[[133.82995605, 34.71903992], [134.00022268, 34.71903992], [134.00022268, 34.57897008], [133.82995605, 34.57897008], [133.82995605, 34.71903992]]]
Okayama2_E	[[[134.82995605, 34.71903992], [135.00022268, 34.71903992], [135.00022268, 34.57897008], [134.82995605, 34.57897008], [134.82995605, 34.71903992]]]
Okayama2_W	[[[132.82995605, 34.71903992], [133.00022268, 34.71903992], [133.00022268, 34.57897008], [132.82995605, 34.57897008], [132.82995605, 34.71903992]]]
Oran2_C	[[[-0.68664551, 35.73759515], [-0.51088572, 35.73759515], [-0.51088572, 35.61713393], [-0.68664551, 35.61713393], [-0.68664551, 35.73759515]]]
Oran2_E	[[[0.31335449, 35.73759515], [0.48911428, 35.73759515], [0.48911428, 35.61713393], [0.31335449, 35.61713393], [0.31335449, 35.73759515]]]
Oran2_W	[[[-1.68664551, 35.73759515], [-1.51088572, 35.73759515], [-1.51088572, 35.61713393], [-1.68664551, 35.61713393], [-1.68664551, 35.73759515]]]
Osaka2_C	[[[135.4119873, 34.83184115], [135.63718557, 34.83184115], [135.63718557, 34.6467839], [135.4119873, 34.6467839], [135.4119873, 34.83184115]]]
Osaka2_E	[[[136.4119873, 34.83184115], [136.63718557, 34.83184115], [136.63718557, 34.6467839], [136.4119873, 34.6467839], [136.4119873, 34.83184115]]]
Osaka2_W	[[[134.4119873, 34.83184115], [134.63718557, 34.83184115], [134.63718557, 34.6467839], [134.4119873, 34.6467839], [134.4119873, 34.83184115]]]
PalmSprings_C	[[[-116.6500320138159, 33.66507041468927], [-116.6587686181019, 33.95280728405203], [-116.2966832034566, 33.95368754846339], [-116.2860977283729, 33.66229622299559], [-116.6500320138159, 33.66507041468927]]]
PalmSprings_E	[[[-115.6500320138159, 33.66507041468927], [-115.6587686181019, 33.95280728405203], [-115.2966832034566, 33.95368754846339], [-115.2860977283729, 33.66229622299559], [-115.6500320138159, 33.66507041468927]]]
PalmSprings_W	[[[-117.6500320138159, 33.66507041468927], [-117.6587686181019, 33.95280728405203], [-117.2966832034566, 33.95368754846339], [-117.2860977283729, 33.66229622299559], [-117.6500320138159, 33.66507041468927]]]
Paris2_C	[[[2.21923828, 48.94415123], [2.49936819, 48.94415123], [2.49936819, 48.75620291], [2.21923828, 48.75620291], [2.21923828, 48.94415123]]]
Paris2_E	[[[3.21923828, 48.94415123], [3.49936819, 48.94415123], [3.49936819, 48.75620291], [3.21923828, 48.75620291], [3.21923828, 48.94415123]]]
Paris2_W	[[[1.21923828, 48.94415123], [1.49936819, 48.94415123], [1.49936819, 48.75620291], [1.21923828, 48.75620291], [1.21923828, 48.94415123]]]
Phoenix_C	[[[-112.26379395, 33.63748924], [-111.93422556, 33.63748924], [-111.93422556, 33.36266758], [-112.26379395, 33.36266758], [-112.26379395, 33.63748924]]]
Phoenix_E	[[[-111.26379395, 33.63748924], [-110.93422556, 33.63748924], [-110.93422556, 33.36266758], [-111.26379395, 33.36266758], [-111.26379395, 33.63748924]]]
Phoenix_W	[[[-113.26379395, 33.63748924], [-112.93422556, 33.63748924], [-112.93422556, 33.36266758], [-113.26379395, 33.36266758], [-113.26379395, 33.63748924]]]
Pimpama_C	[[[153.09448242, -27.59106642], [153.40757132, -27.59106642], [153.40757132, -27.86819761], [153.09448242, -27.86819761], [153.09448242, -27.59106642]]]
Pimpama_E	[[[154.09448242, -27.59106642], [154.40757132, -27.59106642], [154.40757132, -27.86819761], [154.09448242, -27.86819761], [154.09448242, -27.59106642]]]
Pimpama_W	[[[152.09448242, -27.59106642], [152.40757132, -27.59106642], [152.40757132, -27.86819761], [152.09448242, -27.86819761], [152.09448242, -27.59106642]]]
Prescott_C	[[[-112.58789062, 34.69194468], [-112.24733591, 34.69194468], [-112.24733591, 34.41145935], [-112.58789062, 34.41145935], [-112.58789062, 34.69194468]]]
Prescott_E	[[[-111.58789062, 34.69194468], [-111.24733591, 34.69194468], [-111.24733591, 34.41145935], [-111.58789062, 34.41145935], [-111.58789062, 34.69194468]]]
Prescott_W	[[[-113.58789062, 34.69194468], [-113.24733591, 34.69194468], [-113.24733591, 34.41145935], [-113.58789062, 34.41145935], [-113.58789062, 34.69194468]]]
Rio_Janeiro2_C	[[[-43.40698242, -22.74578914], [-43.25868845, -22.74578914], [-43.25868845, -22.88754245], [-43.40698242, -22.88754245], [-43.40698242, -22.74578914]]]
Rio_Janeiro2_E	[[[-42.40698242, -22.74578914], [-42.25868845, -22.74578914], [-42.25868845, -22.88754245], [-42.40698242, -22.88754245], [-42.40698242, -22.74578914]]]
Rio_Janeiro2_W	[[[-44.40698242, -22.74578914], [-44.25868845, -22.74578914], [-44.25868845, -22.88754245], [-44.40698242, -22.88754245], [-44.40698242, -22.74578914]]]
Riyad_C	[[[46.68640137, 24.73685348], [46.84568167, 24.73685348], [46.84568167, 24.59709965], [46.68640137, 24.59709965], [46.68640137, 24.73685348]]]
Riyad_E	[[[47.68640137, 24.73685348], [47.84568167, 24.73685348], [47.84568167, 24.59709965], [47.68640137, 24.59709965], [47.68640137, 24.73685348]]]
Riyad_W	[[[45.68640137, 24.73685348], [45.84568167, 24.73685348], [45.84568167, 24.59709965], [45.68640137, 24.59709965], [45.68640137, 24.73685348]]]
SanJuan2_C	[[[-68.64257812, -31.44272385], [-68.42287302, -31.44272385], [-68.42287302, -31.62530294], [-68.64257812, -31.62530294], [-68.64257812, -31.44272385]]]
SanJuan2_E	[[[-67.64257812, -31.44272385], [-67.42287302, -31.44272385], [-67.42287302, -31.62530294], [-67.64257812, -31.62530294], [-67.64257812, -31.44272385]]]
SanJuan2_W	[[[-69.64257812, -31.44272385], [-69.42287302, -31.44272385], [-69.42287302, -31.62530294], [-69.64257812, -31.62530294], [-69.64257812, -31.44272385]]]
Santa_Cruz_C	[[[-16.49047852, 28.65203063], [-16.17738962, 28.65203063], [-16.17738962, 28.37208771], [-16.49047852, 28.37208771], [-16.49047852, 28.65203063]]]
Santa_Cruz_E	[[[-15.49047852, 28.65203063], [-15.17738962, 28.65203063], [-15.17738962, 28.37208771], [-15.49047852, 28.37208771], [-15.49047852, 28.65203063]]]
Santa_Cruz_W	[[[-17.49047852, 28.65203063], [-17.17738962, 28.65203063], [-17.17738962, 28.37208771], [-17.49047852, 28.37208771], [-17.49047852, 28.65203063]]]
Santiago2_C	[[[-70.76843262, -33.34888479], [-70.54323435, -33.34888479], [-70.54323435, -33.53679818], [-70.76843262, -33.53679818], [-70.76843262, -33.34888479]]]
Santiago2_E	[[[-69.76843262, -33.34888479], [-69.54323435, -33.34888479], [-69.54323435, -33.53679818], [-69.76843262, -33.53679818], [-69.76843262, -33.34888479]]]
Santiago2_W	[[[-71.76843262, -33.34888479], [-71.54323435, -33.34888479], [-71.54323435, -33.53679818], [-71.76843262, -33.53679818], [-71.76843262, -33.34888479]]]
SantiagodelEstero2_C	[[[-64.34692383, -27.71271026], [-64.18764353, -27.71271026], [-64.18764353, -27.85362834], [-64.34692383, -27.85362834], [-64.34692383, -27.71271026]]]
SantiagodelEstero2_E	[[[-63.34692383, -27.71271026], [-63.18764353, -27.71271026], [-63.18764353, -27.85362834], [-63.34692383, -27.85362834], [-63.34692383, -27.71271026]]]
SantiagodelEstero2_W	[[[-65.34692383, -27.71271026], [-65.18764353, -27.71271026], [-65.18764353, -27.85362834], [-65.34692383, -27.85362834], [-65.34692383, -27.71271026]]]
SaoPaulo2_C	[[[-46.64245605, -23.47836236], [-46.48866892, -23.47836236], [-46.48866892, -23.61934202], [-46.64245605, -23.61934202], [-46.64245605, -23.47836236]]]
SaoPaulo2_E	[[[-45.64245605, -23.47836236], [-45.48866892, -23.47836236], [-45.48866892, -23.61934202], [-45.64245605, -23.61934202], [-45.64245605, -23.47836236]]]
SaoPaulo2_W	[[[-47.64245605, -23.47836236], [-47.48866892, -23.47836236], [-47.48866892, -23.61934202], [-47.64245605, -23.61934202], [-47.64245605, -23.47836236]]]
Seattle2_C	[[[-122.4206543, 47.6024593], [-122.21193552, 47.6024593], [-122.21193552, 47.46153702], [-122.4206543, 47.46153702], [-122.4206543, 47.6024593]]]
Seattle2_E	[[[-121.4206543, 47.6024593], [-121.21193552, 47.6024593], [-121.21193552, 47.46153702], [-121.4206543, 47.46153702], [-121.4206543, 47.6024593]]]
Seattle2_W	[[[-123.4206543, 47.6024593], [-123.21193552, 47.6024593], [-123.21193552, 47.46153702], [-123.4206543, 47.46153702], [-123.4206543, 47.6024593]]]
Setif_C	[[[5.21850586, 36.31069878], [5.56455374, 36.31069878], [5.56455374, 36.03134913], [5.21850586, 36.03134913], [5.21850586, 36.31069878]]]
Setif_E	[[[6.21850586, 36.31069878], [6.56455374, 36.31069878], [6.56455374, 36.03134913], [6.21850586, 36.03134913], [6.21850586, 36.31069878]]]
Setif_W	[[[4.21850586, 36.31069878], [4.56455374, 36.31069878], [4.56455374, 36.03134913], [4.21850586, 36.03134913], [4.21850586, 36.31069878]]]
Seville_C	[[[-6.14685059, 37.492294], [-5.79530954, 37.492294], [-5.79530954, 37.20847375], [-6.14685059, 37.20847375], [-6.14685059, 37.492294]]]
Seville_E	[[[-5.14685059, 37.492294], [-4.79530954, 37.492294], [-4.79530954, 37.20847375], [-5.14685059, 37.20847375], [-5.14685059, 37.492294]]]
Seville_W	[[[-7.14685059, 37.492294], [-6.79530954, 37.492294], [-6.79530954, 37.20847375], [-7.14685059, 37.20847375], [-7.14685059, 37.492294]]]
Shangai2_C	[[[121.70654297, 31.0717559], [121.92624807, 31.0717559], [121.92624807, 30.88810193], [121.70654297, 30.88810193], [121.70654297, 31.0717559]]]
Shangai2_E	[[[122.70654297, 31.0717559], [122.92624807, 31.0717559], [122.92624807, 30.88810193], [122.70654297, 30.88810193], [122.70654297, 31.0717559]]]
Shangai2_W	[[[120.70654297, 31.0717559], [120.92624807, 31.0717559], [120.92624807, 30.88810193], [120.70654297, 30.88810193], [120.70654297, 31.0717559]]]
Stocklom2_C	[[[17.88024902, 59.42552176], [18.25376272, 59.42552176], [18.25376272, 59.24061646], [17.88024902, 59.24061646], [17.88024902, 59.42552176]]]
Stocklom2_E	[[[18.88024902, 59.42552176], [19.25376272, 59.42552176], [19.25376272, 59.24061646], [18.88024902, 59.24061646], [18.88024902, 59.42552176]]]
Stocklom2_W	[[[16.88024902, 59.42552176], [17.25376272, 59.42552176], [17.25376272, 59.24061646], [16.88024902, 59.24061646], [16.88024902, 59.42552176]]]
Tokyo2_C	[[[139.65270996, 35.80890404], [139.87790823, 35.80890404], [139.87790823, 35.62159934], [139.65270996, 35.62159934], [139.65270996, 35.80890404]]]
Tokyo2_E	[[[140.65270996, 35.80890404], [140.87790823, 35.80890404], [140.87790823, 35.62159934], [140.65270996, 35.62159934], [140.65270996, 35.80890404]]]
Tokyo2_W	[[[138.65270996, 35.80890404], [138.87790823, 35.80890404], [138.87790823, 35.62159934], [138.65270996, 35.62159934], [138.65270996, 35.80890404]]]
Toulouse2_C	[[[1.3293457, 43.67184498], [1.52158499, 43.67184498], [1.52158499, 43.52865341], [1.3293457, 43.52865341], [1.3293457, 43.67184498]]]
Toulouse2_E	[[[2.3293457, 43.67184498], [2.52158499, 43.67184498], [2.52158499, 43.52865341], [2.3293457, 43.52865341], [2.3293457, 43.67184498]]]
Toulouse2_W	[[[0.3293457, 43.67184498], [0.52158499, 43.67184498], [0.52158499, 43.52865341], [0.3293457, 43.52865341], [0.3293457, 43.67184498]]]
Ulaan_Chab_C	[[[112.96691895, 41.16624934], [113.285501, 41.16624934], [113.285501, 40.89276964], [112.96691895, 40.89276964], [112.96691895, 41.16624934]]]
Ulaan_Chab_E	[[[113.96691895, 41.16624934], [114.285501, 41.16624934], [114.285501, 40.89276964], [113.96691895, 40.89276964], [113.96691895, 41.16624934]]]
Ulaan_Chab_W	[[[111.96691895, 41.16624934], [112.285501, 41.16624934], [112.285501, 40.89276964], [111.96691895, 40.89276964], [111.96691895, 41.16624934]]]
Valence_C	[[[-0.63720703, 39.56335317], [-0.28566599, 39.56335317], [-0.28566599, 39.28331048], [-0.63720703, 39.28331048], [-0.63720703, 39.56335317]]]
Valence_E	[[[0.36279297, 39.56335317], [0.71433401, 39.56335317], [0.71433401, 39.28331048], [0.36279297, 39.28331048], [0.36279297, 39.56335317]]]
Valence_W	[[[-1.63720703, 39.56335317], [-1.28566599, 39.56335317], [-1.28566599, 39.28331048], [-1.63720703, 39.28331048], [-1.63720703, 39.56335317]]]
Xuzhou2_C	[[[117.1307373, 34.33436449], [117.30100393, 34.33436449], [117.30100393, 34.19819084], [117.1307373, 34.19819084], [117.1307373, 34.33436449]]]
Xuzhou2_E	[[[118.1307373, 34.33436449], [118.30100393, 34.33436449], [118.30100393, 34.19819084], [118.1307373, 34.19819084], [118.1307373, 34.33436449]]]
Xuzhou2_W	[[[116.1307373, 34.33436449], [116.30100393, 34.33436449], [116.30100393, 34.19819084], [116.1307373, 34.19819084], [116.1307373, 34.33436449]]]
Yancheng2_C	[[[120.04211426, 33.44060944], [120.21787405, 33.44060944], [120.21787405, 33.29382149], [120.04211426, 33.29382149], [120.04211426, 33.44060944]]]
Yancheng2_E	[[[121.04211426, 33.44060944], [121.21787405, 33.44060944], [121.21787405, 33.29382149], [121.04211426, 33.29382149], [121.04211426, 33.44060944]]]
Yancheng2_W	[[[119.04211426, 33.44060944], [119.21787405, 33.44060944], [119.21787405, 33.29382149], [119.04211426, 33.29382149], [119.04211426, 33.44060944]]]
Yangzhou_C	[[[119.1671858951469, 32.49490235299748], [119.5376563931431, 32.49553280513797], [119.5326166940696, 32.20212832678001], [119.1590411650156, 32.20234445259196], [119.1671858951469, 32.49490235299748]]]
Yangzhou_E	[[[120.1671858951469, 32.49490235299748], [120.5376563931431, 32.49553280513797], [120.5326166940696, 32.20212832678001], [120.1590411650156, 32.20234445259196], [120.1671858951469, 32.49490235299748]]]
Yangzhou_W	[[[118.1671858951469, 32.49490235299748], [118.5376563931431, 32.49553280513797], [118.5326166940696, 32.20212832678001], [118.1590411650156, 32.20234445259196], [118.1671858951469, 32.49490235299748]]]
\.


--
-- Data for Name: aoi_log; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.aoi_log ("time", datastrip_id, datasource, message) FROM stdin;
\.


--
-- Data for Name: aoi_postponed_processes; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.aoi_postponed_processes (created_at, aoi, datasource, date_start, date_end, datastrip_id, attempts, id, aoi_name, process_id, force_execution, reason) FROM stdin;
\.


--
-- Data for Name: aoi_processes_log; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.aoi_processes_log (created_at, aoi, aoi_name, datasource, date_start, date_end, datastrip_id, status_code, status_message, process, eup_packet_id) FROM stdin;
\.


--
-- Data for Name: catalog_configuration; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.catalog_configuration (id, description, href) FROM stdin;
\.


--
-- Data for Name: configuration; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.configuration (token_url, authorization_url, refresh_url, certificates_url) FROM stdin;
https://keycloak.alia-space.ovh/realms/copsi-evo/protocol/openid-connect/token	https://keycloak.alia-space.ovh/realms/copsi-evo/protocol/openid-connect/token	https://keycloak.alia-space.ovh/realms/copsi-evo/protocol/openid-connect/token	https://keycloak.alia-space.ovh/realms/copsi-evo/protocol/openid-connect/certs
\.


--
-- Data for Name: datasource; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.datasource (id, configuration, identification_server, label, has_ql) FROM stdin;
S3A OPE	{"hostname": "s3a.prip.copernicus.eu", "protocol": "https", "tcp_port": "443", "search_day_range": 7}	S3A OPE	S3A PRIP ACRI	f
ACRI	{"hostname": "lta.acri.copernicus.eu", "protocol": "https", "tcp_port": "443", "search_day_range": -1}	ACRI	LTA ACRI	f
WERUM	{"hostname": "copernicus-lta.werum.de", "protocol": "https", "tcp_port": "443", "search_day_range": -1}	WERUM	LTA WERUM	f
S5P	{"hostname": "s5p-oda-prip.eoc.dlr.de", "protocol": "https", "tcp_port": "443", "search_day_range": 14}	S5P	S5P PRIP DLR	f
LTA_S5P	{"hostname": "s5p.clas-aip.de", "protocol": "https", "tcp_port": "443", "search_day_range": -1}	LTA_S5P	LTA S5P DLR	f
EXPRIVIA_S1	{"hostname": "lta.exprivia.copernicus.eu", "protocol": "https", "tcp_port": "443", "search_day_range": -1}	EXPRIVIA_S1	LTA EXPRIVIA S1	f
EXPRIVIA_S2	{"hostname": "lta.exprivia.copernicus.eu", "protocol": "https", "tcp_port": "443", "search_day_range": -1}	EXPRIVIA_S2	LTA EXPRIVIA S2	f
EXPRIVIA_S3	{"hostname": "lta.exprivia.copernicus.eu", "protocol": "https", "tcp_port": "443", "search_day_range": -1}	EXPRIVIA_S3	LTA EXPRIVIA S3	f
S1A OPE	{"hostname": "s1a.prip.copernicus.eu", "protocol": "https", "tcp_port": "443", "search_day_range": 14}	S1A OPE	S1A PRIP SERCO	f
CLOUDFERRO	{"hostname": "catalogue.lta.cloudferro.com", "protocol": "https", "tcp_port": "443", "search_day_range": -1}	CLOUDFERRO	LTA CLOUDFERRO	f
CDSE	{"hostname": "catalogue.dataspace.copernicus.eu", "protocol": "https", "tcp_port": "443", "search_day_range": -1}	CDSE	CDSE	t
S2C OPE	{"hostname": "prip.s2c.atos.copernicus.eu", "protocol": "https", "tcp_port": "443", "search_day_range": 7}	S2C OPE	S2C PRIP ATOS	f
S2B OPE	{"hostname": "prip-ovh.s2b.capg.copernicus.eu", "protocol": "https", "tcp_port": "443", "search_day_range": 7}	S2B OPE	S2B PRIP CAPGEMINI	f
S1C SERCO	{"hostname": "s1c.prip.onda-dias.com", "protocol": "https", "tcp_port": "443", "search_day_range": -1}	S1C SERCO	S1C PRIP SERCO	f
S1C WERUM	{"hostname": "prip.s1c.werum.copernicus.eu", "protocol": "https", "tcp_port": "443", "search_day_range": -1}	S1C WERUM	S1C PRIP WERUM	f
S3B TPZ OPE	{"hostname": "s3b.tpz.copernicus.eu", "protocol": "https", "tcp_port": "443", "search_day_range": -1}	S3B TPZ OPE	S3B PRIP TPZ	f
AUXIP	{"hostname": "auxip.copernicus.eu", "protocol": "https", "tcp_port": "443", "search_day_range": -1}	AUXIP	AUXIP	f
REPRO	{"hostname": "s3-ol2repro-prip.copernicus.eu", "protocol": "https", "tcp_port": "9443", "search_day_range": -1}	REPRO	S3 OL2 REPRO PRIP	f
S1D PRIP SERCO	{"hostname": "s1d.prip.copernicus.eu", "protocol": "https", "tcp_port": "443", "search_day_range": -1}	S1D PRIP SERCO	S1D PRIP SERCO	f
GSS	{"hostname": "dhs-test.onda-dias.eu", "protocol": "https", "tcp_port": "443", "search_day_range": -1}	GSS	GSS	f
\.


--
-- Data for Name: datasource_sentinel; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.datasource_sentinel (datasource, sentinel) FROM stdin;
CDSE	SENTINEL-1
CDSE	SENTINEL-2
CDSE	SENTINEL-3
CDSE	SENTINEL-5P
WERUM	SENTINEL-1
WERUM	SENTINEL-2
WERUM	SENTINEL-3
S5P	SENTINEL-5P
CLOUDFERRO	SENTINEL-1
CLOUDFERRO	SENTINEL-2
CLOUDFERRO	SENTINEL-3
LTA_S5P	SENTINEL-5P
EXPRIVIA_S1	SENTINEL-1
EXPRIVIA_S2	SENTINEL-2
EXPRIVIA_S3	SENTINEL-3
ACRI	SENTINEL-1
ACRI	SENTINEL-2
ACRI	SENTINEL-3
ACRI	SENTINEL-5P
S1A OPE	SENTINEL-1
S2B OPE	SENTINEL-2
S3A OPE	SENTINEL-3
S2C OPE	SENTINEL-2
S1C SERCO	SENTINEL-1
S1C WERUM	SENTINEL-1
S3B TPZ OPE	SENTINEL-3
AUXIP	SENTINEL-1
AUXIP	SENTINEL-2
AUXIP	SENTINEL-3
REPRO	SENTINEL-3
S1D PRIP SERCO	SENTINEL-1
GSS	SENTINEL-1
GSS	SENTINEL-2
GSS	SENTINEL-3
GSS	SENTINEL-5P
\.


--
-- Data for Name: download_sessions; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.download_sessions (session_id, auth_server, access_token, access_token_expiration, refresh_token, refresh_token_expiration) FROM stdin;
\.


--
-- Data for Name: email_server_configuration; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.email_server_configuration (id, configuration) FROM stdin;
\.


--
-- Data for Name: identification_server; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.identification_server (id, configuration, access_token, refresh_token, refresh_token_expiration, access_token_expiration) FROM stdin;
S1A OPE	{"name": "S1A OPE", "password": "S1A_PASSWORD", "username": "S1A_USERNAME", "client_id": "S1A_CLIENT_ID", "end_point": "https://s1a.prip.copernicus.eu/auth/realms/prip_s1a/protocol/openid-connect/token"}	\N	\N	\N	\N
S5P	{"name": "S5P", "password": "S5P_PASSWORD", "username": "S5P_USERNAME", "end_point": "https://s5p-oda-prip.eoc.dlr.de/proseo/prip/v1/token"}	\N	\N	\N	\N
ACRI	{"name": "ACRI", "password": "ACRI_PASSWORD", "username": "ACRI_USERNAME", "client_id": "ACRI_CLIENT_Id", "end_point": "https://sso.aip.acri-st.fr/auth/realms/lta/protocol/openid-connect/token"}	\N	\N	\N	\N
CDSE	{"name": "CDSE", "password": "CDSE_PASSWORD", "username": "CDSE_USERNAME", "client_id": "CDSE_CLIENT_ID", "end_point": "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"}	\N	\N	\N	\N
S1C WERUM	{"name": "S1C WERUM", "password": "S1C_WERUM_PASSWORD", "username": "S1C_WERUM_USERNAME", "client_id": "S1C_WERUM_CLIENT_ID", "end_point": "https://keycloak.s1c.werum.de/realms/eops-cps/protocol/openid-connect/token", "client_secret": "S1C_WERUM_CLIENT_SECRET"}	\N	\N	\N	\N
WERUM	{"name": "WERUM", "password": "WERUM_PASSWORD", "username": "WERUM_USERNAME", "client_id": "", "end_point": "https://copernicus-lta.werum.de/oauth/accessToken"}	\N	\N	\N	\N
LTA_S5P	{"name": "LTA_S5P", "password": "S5P_LTA_PASSWORD", "username": "S5P_LTA_USERNAME"}	\N	\N	\N	\N
EXPRIVIA_S1	{"name": "EXPRIVIA_S1", "password": "EXPRIVIA_S1_PASSWORD", "username": "EXPRIVIA_S1_USERNAME", "client_id": "exp-token", "end_point": "https://lta.exprivia.copernicus.eu/s1/getAuthToken"}	\N	\N	\N	\N
EXPRIVIA_S2	{"name": "EXPRIVIA_S2", "password": "EXPRIVIA_S2_PASSWORD", "username": "EXPRIVIA_S2_USERNAME", "client_id": "exp-token", "end_point": "https://lta.exprivia.copernicus.eu/s2/getAuthToken"}	\N	\N	\N	\N
EXPRIVIA_S3	{"name": "EXPRIVIA_S3", "password": "EXPRIVIA_S3_PASSWORD", "username": "EXPRIVIA_S3_USERNAME", "client_id": "exp-token", "end_point": "https://lta.exprivia.copernicus.eu/s3/getAuthToken"}	\N	\N	\N	\N
S2A OPE	{"name": "S2A OPE", "password": "S2A_PASSWORD", "username": "S2A_USERNAME", "client_id": "S2A_CLIENT_ID", "end_point": "https://prip.s2a.atos.copernicus.eu/token", "client_secret": "S2A_CLIENT_SECRET"}	\N	\N	\N	\N
S1C SERCO	{"name": "S1C SERCO", "password": "S1C_SERCO_PASSWORD", "username": "S1C_SERCO_USERNAME", "client_id": "S1C_SERCO_CLIENT_ID", "end_point": "https://s1c.prip.onda-dias.com/auth/realms/prip_s1c/protocol/openid-connect/token"}	\N	\N	\N	\N
S2B OPE	{"name": "S2B OPE", "password": "S2B_PASSWORD", "username": "S2B_USERNAME", "client_id": "S2B_CLIENT_ID", "end_point": "https://prip-ovh.s2b.capg.copernicus.eu/oauth/token"}	\N	\N	\N	\N
S3A OPE	{"name": "S3A OPE", "password": "S2A_PASSWORD", "username": "S2A_USERNAME", "client_id": "S2A_CLIENT_ID", "end_point": "https://s3a.prip.copernicus.eu/auth/realms/S3PS/protocol/openid-connect/token"}	\N	\N	\N	\N
S3B OPE	{"name": "S3B OPE", "password": "S3B_PASSWORD", "username": "S3B_USERNAME", "client_id": "S3B_CLIENT_ID", "end_point": "https://s3b.prip.copernicus.eu/auth/realms/prip_s3b/protocol/openid-connect/token"}	\N	\N	\N	\N
CLOUDFERRO	{"name": "CLOUDFERRO", "password": "CLOUDFERRO_PASSWORD", "username": "CLOUDFERRO_USERNAME", "client_id": "CLOUDFERRO_CLIENT_ID", "end_point": "https://auth.lta.cloudferro.com/auth/realms/lta/protocol/openid-connect/token"}	\N	\N	\N	\N
S2C OPE	{"name": "S2C OPE", "password": "S2C_PASSWORD", "username": "S2C_USERNAME", "client_id": "S2C_CLIENT_ID", "end_point": "https://prip.s2c.atos.copernicus.eu/token", "client_secret": "S2C_CLIENT_SECRET"}	\N	\N	\N	\N
S3B TPZ OPE	{"name": "S3B TPZ OPE", "password": "S3B_TELESPAZIO_PASSWORD", "username": "S3B_TELESPAZIO_USERNAME", "client_id": "S3B_TELESPAZIO_CLIENT_ID", "end_point": "https://s3b.tpz.copernicus.eu/auth/realms/s3realm/protocol/openid-connect/token", "client_secret": "S3B_TELESPAZIO_CLIENT_SECRET"}	\N	\N	\N	\N
AUXIP	{"name": "AUXIP", "password": "AUXIP_PASSWORD", "username": "AUXIP_USERNAME", "client_id": "AUXIP_CLIENT_ID", "end_point": "https://auxip.copernicus.eu/getAuthToken/", "client_secret": "AIXIP_CLIENT_SECRET"}	\N	\N	0	0
REPRO	{"name": "REPRO", "password": "REPRO_PASSWORD", "username": "REPRO_USERNAME"}	\N	\N	0	0
S1D PRIP SERCO	{"name": "S1D PRIP SERCO", "password": "S1D_SERCO_PASSWORD", "username": "S1D_SERCO_USERNAME", "client_id": "S1D_SERCO_CLINET_ID", "end_point": "https://s1d.prip.copernicus.eu/auth/realms/prip_s1d/protocol/openid-connect/token"}	\N	\N	\N	\N
GSS	{"name": "GSS", "password": "GSS_PASSWORD", "username": "GSS_USERNAME", "client_id": "GSS_CLIENT_ID", "end_point": "https://collaborative-dhs.onda-dias.eu/auth/realms/collaborative-dhs/protocol/openid-connect/token"}	\N	\N	\N	\N
\.


--
-- Data for Name: indexer_configuration; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.indexer_configuration (index_name, hostname, tcp_port, scheme) FROM stdin;
\.


--
-- Data for Name: metadatasource_reference; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.metadatasource_reference (metadatasource, datasource) FROM stdin;
\.


--
-- Data for Name: processor_configuration; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.processor_configuration (id, configuration) FROM stdin;
\.


--
-- Data for Name: quick_look; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.quick_look (packet_id, image, id, response_item) FROM stdin;
\.


--
-- Data for Name: response; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.response (id, datasource, json_response, error, error_code, total, session, "position") FROM stdin;
\.


--
-- Data for Name: response_item; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.response_item (id, body, "position", response) FROM stdin;
\.


--
-- Data for Name: s3_configuration; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.s3_configuration (bucket_name, endpoint, region_name, aws_access_key_id, aws_secret_access_key) FROM stdin;
\.


--
-- Data for Name: session; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.session (id, user_id, error, error_code, session_id, request) FROM stdin;
\.


--
-- Data for Name: users; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.users (id) FROM stdin;
56d47a39-0c5c-4812-90c6-6c6f340d4336
\.


--
-- Data for Name: users_datasources; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.users_datasources (user_id, datasource_id) FROM stdin;
\.


--
-- Name: aoi_postponed_processes_id_seq; Type: SEQUENCE SET; Schema: public; Owner: postgres
--

SELECT pg_catalog.setval('public.aoi_postponed_processes_id_seq', 1, false);


--
-- Name: quick_look_id_seq; Type: SEQUENCE SET; Schema: public; Owner: postgres
--

SELECT pg_catalog.setval('public.quick_look_id_seq', 10, true);


--
-- Name: quick_look_response_item_seq; Type: SEQUENCE SET; Schema: public; Owner: postgres
--

SELECT pg_catalog.setval('public.quick_look_response_item_seq', 1, false);


--
-- Name: response_id_seq; Type: SEQUENCE SET; Schema: public; Owner: postgres
--

SELECT pg_catalog.setval('public.response_id_seq', 13, true);


--
-- Name: response_item_id_seq; Type: SEQUENCE SET; Schema: public; Owner: postgres
--

SELECT pg_catalog.setval('public.response_item_id_seq', 1, false);


--
-- Name: response_item_response_seq; Type: SEQUENCE SET; Schema: public; Owner: postgres
--

SELECT pg_catalog.setval('public.response_item_response_seq', 1, false);


--
-- Name: response_session_seq; Type: SEQUENCE SET; Schema: public; Owner: postgres
--

SELECT pg_catalog.setval('public.response_session_seq', 1, false);


--
-- Name: session_id_seq; Type: SEQUENCE SET; Schema: public; Owner: postgres
--

SELECT pg_catalog.setval('public.session_id_seq', 19, true);


--
-- Name: aoi_postponed_processes aoi_postponed_processes_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.aoi_postponed_processes
    ADD CONSTRAINT aoi_postponed_processes_pkey PRIMARY KEY (id);


--
-- Name: datasource datasource_label_key; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.datasource
    ADD CONSTRAINT datasource_label_key UNIQUE (label);


--
-- Name: datasource datasource_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.datasource
    ADD CONSTRAINT datasource_pkey PRIMARY KEY (id);


--
-- Name: datasource_sentinel datasource_sentinel_datasource_sentinel_key; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.datasource_sentinel
    ADD CONSTRAINT datasource_sentinel_datasource_sentinel_key UNIQUE (datasource, sentinel);


--
-- Name: download_sessions download_sessions_session_id_auth_server_key; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.download_sessions
    ADD CONSTRAINT download_sessions_session_id_auth_server_key UNIQUE (session_id, auth_server);


--
-- Name: email_server_configuration email_server_configuration_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.email_server_configuration
    ADD CONSTRAINT email_server_configuration_pkey PRIMARY KEY (id);


--
-- Name: identification_server identification_server_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.identification_server
    ADD CONSTRAINT identification_server_pkey PRIMARY KEY (id);


--
-- Name: metadatasource_reference metadatasource_reference_datasource_key; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.metadatasource_reference
    ADD CONSTRAINT metadatasource_reference_datasource_key UNIQUE (datasource);


--
-- Name: processor_configuration processor_configuration_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.processor_configuration
    ADD CONSTRAINT processor_configuration_pkey PRIMARY KEY (id);


--
-- Name: quick_look quick_look_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.quick_look
    ADD CONSTRAINT quick_look_pkey PRIMARY KEY (id);


--
-- Name: response_item response_item_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.response_item
    ADD CONSTRAINT response_item_pkey PRIMARY KEY (id);


--
-- Name: response response_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.response
    ADD CONSTRAINT response_pkey PRIMARY KEY (id);


--
-- Name: session session_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.session
    ADD CONSTRAINT session_pkey PRIMARY KEY (id);


--
-- Name: session unique_couple; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.session
    ADD CONSTRAINT unique_couple UNIQUE (user_id, session_id);


--
-- Name: users_datasources users_datasources_user_id_datasource_id_key; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.users_datasources
    ADD CONSTRAINT users_datasources_user_id_datasource_id_key UNIQUE (user_id, datasource_id);


--
-- Name: users users_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (id);


--
-- Name: process_id_postponed_index; Type: INDEX; Schema: public; Owner: postgres
--

CREATE UNIQUE INDEX process_id_postponed_index ON public.aoi_postponed_processes USING btree (process_id);


--
-- Name: datasource_sentinel datasource_sentinel_datasource_fkey; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.datasource_sentinel
    ADD CONSTRAINT datasource_sentinel_datasource_fkey FOREIGN KEY (datasource) REFERENCES public.datasource(id) ON DELETE CASCADE;


--
-- Name: download_sessions download_sessions_auth_server_fkey; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.download_sessions
    ADD CONSTRAINT download_sessions_auth_server_fkey FOREIGN KEY (auth_server) REFERENCES public.identification_server(id);


--
-- Name: users_datasources fk_datasource; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.users_datasources
    ADD CONSTRAINT fk_datasource FOREIGN KEY (datasource_id) REFERENCES public.datasource(id);


--
-- Name: datasource fk_identification_server; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.datasource
    ADD CONSTRAINT fk_identification_server FOREIGN KEY (identification_server) REFERENCES public.identification_server(id);


--
-- Name: users_datasources fk_user; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.users_datasources
    ADD CONSTRAINT fk_user FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: metadatasource_reference metadatasource_reference_datasource_fkey; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.metadatasource_reference
    ADD CONSTRAINT metadatasource_reference_datasource_fkey FOREIGN KEY (datasource) REFERENCES public.datasource(id) ON DELETE CASCADE;


--
-- Name: metadatasource_reference metadatasource_reference_metadatasource_fkey; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.metadatasource_reference
    ADD CONSTRAINT metadatasource_reference_metadatasource_fkey FOREIGN KEY (metadatasource) REFERENCES public.datasource(id) ON DELETE CASCADE;


--
-- Name: quick_look quick_look_response_item_fkey; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.quick_look
    ADD CONSTRAINT quick_look_response_item_fkey FOREIGN KEY (response_item) REFERENCES public.response_item(id) ON DELETE CASCADE;


--
-- Name: response_item response_item_response_fkey; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.response_item
    ADD CONSTRAINT response_item_response_fkey FOREIGN KEY (response) REFERENCES public.response(id) ON DELETE CASCADE;


--
-- Name: response response_session_fkey; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.response
    ADD CONSTRAINT response_session_fkey FOREIGN KEY (session) REFERENCES public.session(id) ON DELETE CASCADE;


--
-- PostgreSQL database dump complete
--

\unrestrict vX9McwSXZVXPaFFr6OqM0a3Z7AYJdicBMIpmOy9EVJF2oBKIbOyP4RThLorMsDb

