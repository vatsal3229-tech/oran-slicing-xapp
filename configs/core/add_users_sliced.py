#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Derived from upstream/srsRAN_Project/docker/open5gs/add_users.py
# (Copyright 2021-2025 Software Radio Systems Limited, AGPL-3.0).
# Change: each subscriber gets its own slice (SST + SD) from two extra CSV
# columns, instead of the hard-coded {"sst": 1}. The subscriber document
# layout ("slice": [{"sst": int, "sd": "hex6", ...}]) follows
# open5gs v2.7.0 misc/db/open5gs-dbctl (add_ue_with_slice).
#
# Mounted into the Open5GS container as /open5gs/add_users.py, so the upstream
# entrypoint calls it unchanged:
#   python3 add_users.py --mongodb ${MONGODB_IP} --subscriber_data ${SUBSCRIBER_DB}
# This runs inside the container (Python 3 there); it is not part of the
# project's Python package.

import sys

import click
import pymongo
from misc.db.python.Open5GS import Open5GS  # provided by the open5gs source tree


def build_subscriber(imsi, key, opc, op, amf, qci, ip_alloc, sst, sd, apn="srsapn"):
    session = {
        "name": apn,
        "type": 3,
        "pcc_rule": [],
        "ambr": {"uplink": {"value": 1, "unit": 3}, "downlink": {"value": 1, "unit": 3}},
        "qos": {
            "index": int(qci),
            "arp": {"priority_level": 8, "pre_emption_capability": 1, "pre_emption_vulnerability": 1},
        },
    }
    if ip_alloc:
        session["ue"] = {"ipv4": ip_alloc}
    slice_entry = {"sst": int(sst), "default_indicator": True, "session": [session]}
    if sd:
        slice_entry["sd"] = sd.lower()
    return {
        "imsi": imsi,
        "subscribed_rau_tau_timer": 12,
        "network_access_mode": 2,
        "subscriber_status": 0,
        "access_restriction_data": 32,
        "slice": [slice_entry],
        "ambr": {"uplink": {"value": 1, "unit": 3}, "downlink": {"value": 1, "unit": 3}},
        "security": {"k": key, "amf": amf, "op": op, "opc": opc},
        "schema_version": 1,
        "__v": 0,
    }


def parse_csv(path):
    subs = []
    with open(path) as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            fields = line.split(",")
            if len(fields) != 10:
                print(f"bad line (need 10 fields): {line}")
                return None
            _name, imsi, key, op_type, op_c, amf, qci, ip_alloc, sst, sd = fields
            op, opc = (op_c, None) if op_type == "op" else (None, op_c)
            subs.append(dict(imsi=imsi, key=key, op=op, opc=opc, amf=amf, qci=qci,
                             ip_alloc=ip_alloc, sst=sst, sd=sd))
    return subs


@click.command()
@click.option("--mongodb", default="127.0.0.1")
@click.option("--mongodb_port", default=27017)
@click.option("--subscriber_data", required=True, help="path to the 10-column subscriber CSV")
def main(mongodb, mongodb_port, subscriber_data):
    subs = parse_csv(subscriber_data)
    if not subs:
        sys.exit(1)
    client = Open5GS(mongodb, mongodb_port)
    for s in subs:
        doc = build_subscriber(**s)
        try:
            print(client.AddSubscriber(doc))
        except pymongo.errors.DuplicateKeyError:
            print(f"UE (IMSI={s['imsi']}) exists, updating")
            print(client.UpdateSubscriber(s["imsi"], doc))
        print(f"provisioned {s['imsi']} on slice sst={s['sst']} sd={s['sd']}")


if __name__ == "__main__":
    main()
