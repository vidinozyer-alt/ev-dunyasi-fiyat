#!/usr/bin/env bash
set -o errexit
pip install -r requirements.txt
python -c "from app import app, db, veritabani_olustur; app.app_context().push(); veritabani_olustur()"
