# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Well-known package names per ecosystem: a new name close to one of these is looked at twice.

Written by hand from common usage; it is a list of what is familiar, not of what is safe.
"""

from __future__ import annotations

PYPI = """
requests urllib3 certifi charset-normalizer idna setuptools wheel pip pip-tools numpy pandas scipy
matplotlib seaborn scikit-learn tensorflow keras torch torchvision torchaudio pytorch-lightning
transformers tokenizers datasets accelerate huggingface-hub safetensors sentencepiece openai
anthropic langchain langchain-core langchain-community llama-index litellm tiktoken pydantic
pydantic-settings fastapi starlette uvicorn gunicorn flask django djangorestframework flask-cors
werkzeug jinja2 markupsafe click typer rich textual prompt-toolkit colorama tqdm pyyaml toml tomli
tomlkit python-dotenv attrs cattrs marshmallow sqlalchemy alembic psycopg2 psycopg2-binary pymysql
mysqlclient pymongo redis celery kombu boto3 botocore s3transfer aiobotocore google-cloud-storage
google-auth google-api-python-client googleapis-common-protos grpcio grpcio-tools protobuf
requests-oauthlib oauthlib httpx httpcore anyio sniffio aiohttp aiosignal frozenlist multidict yarl
pytest pytest-cov pytest-mock pytest-asyncio pytest-xdist coverage tox nox black isort flake8 pylint
mypy ruff pyflakes pycodestyle pydocstyle bandit pre-commit hypothesis faker factory-boy responses
mock freezegun parameterized six pillow opencv-python opencv-python-headless imageio scikit-image
networkx sympy statsmodels plotly bokeh dash altair streamlit gradio jupyter jupyterlab notebook
ipython ipykernel ipywidgets jupyter-client nbformat nbconvert pyzmq tornado twisted gevent
eventlet websockets websocket-client paramiko fabric invoke pexpect psutil docker kubernetes ansible
boto pyjwt cryptography pyopenssl bcrypt passlib argon2-cffi itsdangerous python-jose pyasn1 rsa
ecdsa beautifulsoup4 lxml html5lib soupsieve scrapy selenium playwright feedparser markdown mistune
commonmark docutils sphinx mkdocs mkdocs-material jsonschema jsonpointer jmespath simplejson orjson
ujson msgpack pyarrow fastparquet polars dask numba cython cffi pybind11 setuptools-scm hatchling
flit poetry poetry-core pipenv virtualenv pipx uv build twine packaging importlib-metadata
importlib-resources zipp typing-extensions typing-inspect pluggy iniconfig pytz tzdata
python-dateutil arrow pendulum babel humanize tabulate prettytable texttable termcolor blessed urwid
pygments docopt configargparse python-decouple environs loguru structlog sentry-sdk datadog
prometheus-client opentelemetry-api opentelemetry-sdk requests-toolbelt pycurl chardet regex nltk
spacy gensim textblob wordcloud emoji unidecode ftfy jieba pymupdf pypdf pypdf2 pdfplumber
pdfminer-six reportlab fpdf2 python-docx openpyxl xlrd xlsxwriter python-pptx tablib xmltodict
defusedxml pyserial pygame pyglet pyqt5 pyside6 pywin32 pyautogui pynput pyperclip plyer watchdog
schedule apscheduler croniter tenacity backoff ratelimit cachetools diskcache joblib dill
cloudpickle pathos multiprocess ray dramatiq huey rq arq pika aio-pika kafka-python confluent-kafka
zeep pycryptodome pycrypto keyring secretstorage pyinstaller cx-freeze nuitka qrcode pyopengl
"""

NPM = """
react react-dom react-router react-router-dom next vue nuxt svelte @angular/core @angular/common
solid-js preact ember-source jquery lodash underscore ramda moment dayjs date-fns luxon express koa
koa-router fastify @hapi/hapi restify @nestjs/core socket.io socket.io-client ws axios node-fetch got
superagent request isomorphic-fetch cross-fetch undici form-data qs query-string url-parse debug
chalk colors kleur picocolors ansi-styles commander yargs minimist meow inquirer prompts enquirer ora
cli-progress progress boxen figlet nodemon pm2 forever dotenv dotenv-expand cross-env env-cmd config
convict joi yup zod ajv ajv-formats validator uuid nanoid shortid crypto-js bcrypt bcryptjs
jsonwebtoken jose passport passport-local helmet cors morgan body-parser cookie-parser express-session
multer compression mongoose mongodb sequelize sqlite3 better-sqlite3 pg mysql mysql2 knex prisma
@prisma/client typeorm redis ioredis typescript ts-node tsx esbuild vite webpack webpack-cli rollup
parcel @babel/core @babel/preset-env @babel/cli @babel/node eslint prettier stylelint jest vitest
mocha chai sinon supertest cypress puppeteer @playwright/test @testing-library/react
@testing-library/jest-dom nyc c8 husky lint-staged @commitlint/cli semantic-release standard
concurrently rimraf mkdirp glob fast-glob globby minimatch micromatch chokidar fs-extra graceful-fs
del execa shelljs cross-spawn tar archiver adm-zip unzipper yauzl jszip sharp jimp canvas pdf-lib
pdfkit pdf-parse marked markdown-it remark rehype unified cheerio jsdom htmlparser2 parse5 xml2js
fast-xml-parser papaparse csv-parse csv-stringify xlsx exceljs d3 chart.js three leaflet
tailwindcss postcss autoprefixer sass less stylus bootstrap @mui/material @emotion/react
@emotion/styled styled-components tailwind-merge clsx classnames immer redux @reduxjs/toolkit
react-redux zustand mobx rxjs recoil jotai swr @tanstack/react-query next-auth openai
@anthropic-ai/sdk langchain @langchain/core ollama cohere-ai replicate @google/generative-ai ai
node-cron cron agenda bull bullmq amqplib kafkajs nodemailer @sendgrid/mail twilio stripe aws-sdk
@aws-sdk/client-s3 firebase firebase-admin googleapis @google-cloud/storage electron
electron-builder pkg nexe node-gyp node-addon-api bindings prebuild-install tree-kill ps-tree which
semver lru-cache node-cache nock msw @faker-js/faker chance moment-timezone numeral big.js decimal.js
bignumber.js mathjs
"""

CRATES = """
serde serde_json serde_derive tokio tokio-util tokio-stream async-trait futures futures-util hyper
reqwest rand rand_core regex lazy_static once_cell log env_logger tracing tracing-subscriber clap
anyhow thiserror chrono time uuid url http axum actix-web actix-rt warp rocket tonic prost bytes
memchr itertools rayon crossbeam crossbeam-channel parking_lot dashmap smallvec indexmap hashbrown
fnv ahash sha2 sha1 md-5 hmac aes rsa ring rustls openssl native-tls base64 hex bincode toml
serde_yaml csv image png zip flate2 tar walkdir glob globset ignore tempfile dirs home which nix
libc winapi windows cc bindgen cmake pkg-config rusqlite diesel sqlx sea-orm redis mongodb sled
num num-traits num-bigint num-integer num-complex ndarray nalgebra criterion proptest mockall
pretty_assertions insta cfg-if bitflags byteorder smol async-std futures-lite pin-project
pin-project-lite crossterm ratatui termion dialoguer indicatif colored owo-colors console syn quote
proc-macro2 libloading wasmtime mime semver petgraph unicode-width unicode-segmentation strsim
"""

LISTS = {"PyPI": PYPI.split(), "npm": NPM.split(), "crates.io": CRATES.split()}
