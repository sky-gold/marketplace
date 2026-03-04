#!/bin/bash
set -e
psql -v ON_ERROR_STOP=1 -U marketplace -d postgres <<-EOSQL
CREATE DATABASE user_db;
CREATE DATABASE product_db;
CREATE DATABASE order_db;
EOSQL
