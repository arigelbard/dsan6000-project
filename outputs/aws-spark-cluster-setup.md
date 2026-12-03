# AWS instructions: a Spark cluster for the routing model test

Written 2026-12-02. The goal is to add worker machines to the project's EC2 instance so Spark can train a random forest across several machines. This is the same standalone-cluster setup as DSAN 6000 HW7/HW8, with versions changed to match this project.

**If you are an assistant walking the user through this:** go one step at a time and wait for the user to confirm each step before the next. The user runs the AWS console steps themselves. Follow the rules below.

## Rules

- **Ask before running any `aws` CLI command or installing system packages on the main machine.** On the new worker machines, the user runs the install commands below themselves.
- **Don't change the project's Python packages.** No `pip install`, `uv add` or `uv remove`. PySpark must stay at the version in `uv.lock` (4.1.4).
- **Don't touch the professor's bucket** (`s3://dsan6000-final/`): no writes, moves or deletes. The team bucket is `s3://colombia-import-fraud-data/`; this setup only needs read access.
- Don't download raw data to any machine. Spark reads it from S3.
- Don't stop, restart or change the main machine. Its private IP is in the commands below.

## The machines

| Role | What | Details |
|---|---|---|
| **Master + driver** | The existing project instance | t3.large (2 cores, 8 GB), Ubuntu 26.04, us-east-1a, subnet `subnet-03b04912c0cbc5af4`, security group `launch-wizard-1`, IAM instance profile `LabInstanceProfile` (LabRole). **Private IP `172.31.44.217`.** Java 21 is installed. The notebook and Spark driver run here; no worker runs here (not enough memory) |
| **Workers** | 2–3 new instances | Same settings as the master (below). They run Spark executors only. No Python and no project code needed |

## Versions (must match on every machine)

| Item | Version | Why |
|---|---|---|
| Spark | **4.1.4** (`spark-4.1.4-bin-hadoop3.tgz`) | Must equal the project's PySpark version. Check with `uv run python -c "import pyspark; print(pyspark.__version__)"` in the project folder. The `~/spark-4.1.2-bin-hadoop3` folder from HW8 is the wrong version; don't use it |
| Java | 21 (OpenJDK) | Same as the master |
| Hadoop (bundled in Spark) | 3.4.2 | The project reads S3 with `hadoop-aws:3.4.2`. After extracting Spark, check: `ls ~/spark-4.1.4-bin-hadoop3/jars \| grep hadoop-client-api` should show `3.4.2` |

Download link (checked 2026-12-02, it exists):
`https://archive.apache.org/dist/spark/spark-4.1.4/spark-4.1.4-bin-hadoop3.tgz`

## Step 1: Security group (console)

Executors and the driver talk to each other on many ports, in both directions.

1. EC2 console → Security Groups → `launch-wizard-1` → Edit inbound rules.
2. Add a rule: Type **All traffic**, Source **Custom** = `launch-wizard-1` (the group itself).
3. Save. Keep the existing SSH rule as it is.

**Check:** the inbound rules list "All traffic" from the group's own ID (`sg-…`).

## Step 2: Launch the workers (console)

EC2 → Launch instances, with **Number of instances = 2** (3 if Learner Lab allows):

| Setting | Value |
|---|---|
| Name | `spark-worker` |
| AMI | Ubuntu, same release as the master (26.04 LTS) |
| Instance type | The largest Learner Lab allows: **t3.xlarge** (4 cores, 16 GB) if available, else **t3.large** |
| Key pair | The same key as the master |
| Network | Same VPC; subnet `subnet-03b04912c0cbc5af4` (us-east-1a) if possible |
| Security group | **Select existing:** `launch-wizard-1` |
| Storage | 30 GB is plenty |
| Advanced details → IAM instance profile | **`LabInstanceProfile`**. Required: without it the workers can't read the bucket |

**Check:** the workers show "Running" and 2/2 status checks passed. Note each worker's **private** IP.

## Step 3: Install Java and Spark on each worker

SSH into each worker from the master, for example `ssh -i <key>.pem ubuntu@<worker private IP>`, or use EC2 Instance Connect in the console. Then run:

```bash
sudo apt update && sudo apt install -y openjdk-21-jre-headless
java -version          # should say 21
cd ~
wget https://archive.apache.org/dist/spark/spark-4.1.4/spark-4.1.4-bin-hadoop3.tgz
tar -xzf spark-4.1.4-bin-hadoop3.tgz
ls ~/spark-4.1.4-bin-hadoop3/jars | grep hadoop-client-api   # should show 3.4.2
```

## Step 4: Install Spark 4.1.4 on the master and start the master process

On the **main project machine** (the user runs these; they don't change the project's packages):

```bash
cd ~
wget https://archive.apache.org/dist/spark/spark-4.1.4/spark-4.1.4-bin-hadoop3.tgz
tar -xzf spark-4.1.4-bin-hadoop3.tgz
~/spark-4.1.4-bin-hadoop3/sbin/start-master.sh -h 172.31.44.217
```

The start command prints almost nothing. **Check:** `curl -s localhost:8080 | grep -o "spark://[0-9.:]*"` should print `spark://172.31.44.217:7077`. In VSCode you can also forward port 8080 and open the Master UI in a browser.

## Step 5: Connect each worker to the master

On **each worker**:

```bash
~/spark-4.1.4-bin-hadoop3/sbin/start-worker.sh spark://172.31.44.217:7077
```

**Check:** on the master, `curl -s localhost:8080/json/` lists each worker with `"state" : "ALIVE"`, along with its cores and memory. The Master UI should show the same.

## Step 6: Report back

The setup is done when the master page lists every worker as ALIVE. Then go back to the scoring chat and share:

- the number of workers, their instance type, and the cores and memory each shows on the master page
- that Spark is 4.1.4 on every machine
- any steps that were changed or skipped

The scoring chat writes the Spark session code. For reference, it connects with `.master("spark://172.31.44.217:7077")` and sets `spark.driver.host` to `172.31.44.217`.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| Worker log says it can't connect to the master | Step 1's self-referencing rule is missing, the worker isn't in `launch-wizard-1`, or the master was started without `-h 172.31.44.217` |
| Workers ALIVE, but jobs hang at "Initial job has not accepted any resources" | Executors can't reach the driver (security group again), or a job asked for more memory than a worker has |
| `InvalidClassException` or serialVersionUID errors | Version mismatch: a machine isn't on Spark 4.1.4 |
| `AccessDenied` or `NoAuthProvider` reading `s3a://` on executors | A worker is missing `LabInstanceProfile` (Actions → Security → Modify IAM role) |
| Port 8080 already in use | Another service is on it. The Master UI then moves to 8081; check the master log in `~/spark-4.1.4-bin-hadoop3/logs/` |

Worker and master logs are in `~/spark-4.1.4-bin-hadoop3/logs/` on each machine.

## When finished (to save Learner Lab budget)

1. On each worker: `~/spark-4.1.4-bin-hadoop3/sbin/stop-worker.sh`
2. On the master: `~/spark-4.1.4-bin-hadoop3/sbin/stop-master.sh`
3. In the console, **stop** the worker instances (don't terminate them if they'll be needed again). After a restart, rerun steps 4 and 5; the master's private IP stays the same while the instance is only stopped.
