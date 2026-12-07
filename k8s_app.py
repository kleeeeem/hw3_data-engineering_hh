import json
import os
import sys
import threading
import time
from collections import Counter
from itertools import combinations

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError


BUCKET = os.environ.get("S3_BUCKET", "hh-lake")
OBJECT_KEY = os.environ.get("S3_KEY", "python_vacancies.jsonl")
ENDPOINT = os.environ.get("S3_ENDPOINT", "http://minio:9000")


def s3_client():
    return boto3.client(
        "s3",
        endpoint_url=ENDPOINT,
        aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


class PeakMemory:
    def __init__(self):
        self.peak = self.current_rss()
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.sample, daemon=True)

    @staticmethod
    def current_rss():
        with open("/proc/self/status", encoding="ascii") as status:
            for line in status:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024
        raise RuntimeError("VmRSS is missing from /proc/self/status")

    def sample(self):
        while not self.stop_event.wait(0.01):
            self.peak = max(self.peak, self.current_rss())

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.thread.join()
        self.peak = max(self.peak, self.current_rss())
        return self.peak / 1024 / 1024


def iter_lines(stream):
    buffer = b""
    while True:
        chunk = stream.read(1024 * 64)
        if not chunk:
            break
        lines = (buffer + chunk).split(b"\n")
        buffer = lines.pop()
        for line in lines:
            if line.strip():
                yield line
    if buffer.strip():
        yield buffer


def pair_counts(vacancies):
    counts = Counter()
    for vacancy in vacancies:
        skills = sorted(
            set(
                skill.strip().lower()
                for skill in vacancy.get("key_skills", [])
                if skill.strip()
            )
        )
        counts.update(combinations(skills, 2))
    return counts


def upload_dataset():
    s3 = s3_client()
    try:
        s3.head_bucket(Bucket=BUCKET)
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") not in {
            "404",
            "NoSuchBucket",
            "NotFound",
        }:
            raise
        s3.create_bucket(Bucket=BUCKET)
    with open("/app/python_vacancies.jsonl", "rb") as source:
        record_count = sum(1 for line in source if line.strip())
    with open("/app/python_vacancies.jsonl", "rb") as source:
        s3.upload_fileobj(source, BUCKET, OBJECT_KEY)
    s3.put_object(
        Bucket=BUCKET,
        Key="metadata/dataset.json",
        Body=json.dumps({"records": record_count}).encode("utf-8"),
        ContentType="application/json",
    )
    print(f"Uploaded s3://{BUCKET}/{OBJECT_KEY}")
    print(f"Dataset records: {record_count}")


def map_shard():
    s3 = s3_client()
    shard_index = int(os.environ["JOB_COMPLETION_INDEX"])
    shard_count = int(os.environ["SHARD_COUNT"])
    memory = PeakMemory()
    memory.start()
    started = time.time()
    metadata = s3.get_object(Bucket=BUCKET, Key="metadata/dataset.json")
    try:
        total_records = json.loads(metadata["Body"].read())["records"]
    finally:
        metadata["Body"].close()
    first_record = total_records * shard_index // shard_count
    last_record = total_records * (shard_index + 1) // shard_count
    response = s3.get_object(Bucket=BUCKET, Key=OBJECT_KEY)
    counts = Counter()
    shard_records = 0
    for index, line in enumerate(iter_lines(response["Body"])):
        if index < first_record or index >= last_record:
            continue
        vacancy = json.loads(line)
        counts.update(pair_counts([vacancy]))
        shard_records += 1
    response["Body"].close()
    result = [
        {"skills": list(pair), "count": count}
        for pair, count in sorted(counts.items())
    ]
    s3.put_object(
        Bucket=BUCKET,
        Key=f"results/parts/part-{shard_index}.json",
        Body=json.dumps(result, ensure_ascii=False).encode("utf-8"),
        ContentType="application/json",
    )
    peak_mb = memory.stop()
    print(f"Shard: {shard_index}/{shard_count}")
    print(f"Records in source: {total_records}")
    print(f"Record range: [{first_record}, {last_record})")
    print(f"Records in shard: {shard_records}")
    print(f"Unique pairs in shard: {len(counts)}")
    print(f"Peak RSS: {peak_mb:.2f} MiB")
    print(f"Elapsed: {time.time() - started:.2f} sec.")


def reduce_shards():
    s3 = s3_client()
    shard_count = int(os.environ["SHARD_COUNT"])
    totals = Counter()
    for shard_index in range(shard_count):
        key = f"results/parts/part-{shard_index}.json"
        response = s3.get_object(Bucket=BUCKET, Key=key)
        try:
            rows = json.loads(response["Body"].read())
        finally:
            response["Body"].close()
        for row in rows:
            totals[tuple(row["skills"])] += row["count"]
    result = [
        {"skills": list(pair), "count": count}
        for pair, count in sorted(totals.items(), key=lambda item: (-item[1], item[0]))
    ]
    s3.put_object(
        Bucket=BUCKET,
        Key="results/pairs.json",
        Body=json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8"),
        ContentType="application/json",
    )
    print(f"Unique pairs: {len(totals)}")
    print("Top 10 pairs:")
    print(json.dumps(result[:10], ensure_ascii=False, indent=2))
    print("Saved s3://{}/results/pairs.json".format(BUCKET))


def main():
    actions = {
        "upload": upload_dataset,
        "map": map_shard,
        "reduce": reduce_shards,
    }
    if len(sys.argv) != 2 or sys.argv[1] not in actions:
        raise SystemExit("Usage: k8s_app.py upload|map|reduce")
    actions[sys.argv[1]]()


if __name__ == "__main__":
    main()
