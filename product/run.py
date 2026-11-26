#!/usr/bin/env python3
"""Launch a strictly local three-process BackOfficeAI development prototype."""
import argparse
import os
import sys
import time
from pathlib import Path
from boai import core, bulk
from boai.http_services import create_server


def main(argv=None):
    ap=argparse.ArgumentParser(description="Loopback-only local development prototype")
    ap.add_argument("service",choices=["init","api","web","worker"])
    ap.add_argument("--db",default=".local/boai.sqlite3")
    ap.add_argument("--port",type=int,default=0)
    ap.add_argument("--api-port",type=int,default=8766)
    ap.add_argument("--once",action="store_true")
    args=ap.parse_args(argv)
    if os.environ.get("BOAI_MODE")!="dev":
        ap.error("BOAI_MODE=dev is required; production integrations are not implemented")
    if args.service in ("web","api"):
        key=os.environ.get("BOAI_DEV_SECRET","")
        service_port=args.port or (8765 if args.service=="web" else 8766)
        server=create_server(args.service,args.db,key,service_port,api_port=args.api_port)
        print(f"Local {args.service}: http://127.0.0.1:{server.server_port} (NOT PRODUCTION)",flush=True)
        try:server.serve_forever(poll_interval=.2)
        except KeyboardInterrupt:pass
        finally:server.server_close()
        return 0
    db=core.connect(args.db)
    try:
        core.initialize(db)
        if args.service=="init":
            print("Seeded 42 synthetic local actors. No real credentials or Azure resources.")
            return 0
        while True:
            ingest=bulk.process_ingest_once(db)
            outcome=core.process_once(db)
            if ingest!="IDLE": print("bulk ingest:",ingest,flush=True)
            if outcome!="IDLE": print("worker outcome:",outcome,flush=True)
            if args.once: return 0
            time.sleep(.3 if ingest!="IDLE" or outcome!="IDLE" else 1.0)
    finally:db.close()

if __name__=="__main__":sys.exit(main())
