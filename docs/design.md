# gnoto design

Status on 2026-11-12: the design is agreed. Phases 1 to 6, the image and the helper, the
restructure, the job core, the version cache, the lock files and determinism, are built and
tested in a local Slurm test bed and on CMMR's cluster. Phase 7, the integrations, is built
and tested in the test bed against stand-ins for Wrike, S3 and SQS. This file describes the
target.
[migration.md](migration.md) says how to get there from the old repo, and
[decisions.md](decisions.md) records why things are the way they are.

## Summary

gnoto is one installable tool in which a job is a file, and every job runs from a
read-only copy of the exact commit it names. Users install only Apptainer. Wrike,
AWS, Globus and systemd are optional parts around that core.

One rule decides most questions below: **a job's results depend only on the job and
the commit it names.** Site config sets where the job runs and where its results go.

- **Install:** download a release tarball and extract it. With Apptainer on `PATH`, gnoto
  runs as it is. Otherwise `gnoto init --apptainer=<path>` says where it is.
  `gnoto config <section>` adds a section of settings when a site wants one, asking for
  them or taking them as `--<key>=<value>`.
- **Interface:** one `gnoto` command with `init`, `config`, `lint`, `status`, `new`,
  `run`, `start`, `wrike`, `publish`, `cancel`, `resume`, `extend`, `remove`, `prune`,
  `upgrade` and `selftest`.
- **Jobs:** `new` prints a job file, with any values given as `--<key>=<value>`, `lint`
  checks it, and `run` turns it into a record that can re-run the job. `start` does
  `new` and `run` in one step.
- **Versions:** `ampliseq` uses the current release, and `ampliseq@1.2.0` that
  release. Every job runs from a read-only copy of its commit.
- **Tools:** a pinned `gnoto` image holds every tool except Slurm, Apptainer and
  systemd, which a small helper runs on the host.

Nothing is in production, so there's no compatibility or cutover work. A person sets up
Wrike's space, workflow, folder and request form first, as the docs site's guide says,
since Wrike's API can't make a form, and `config` takes them up from the folder. The
other steps done by hand are listed under "Configuring integrations".

## Architecture

Code, state and settings are kept apart. Code is read-only at a commit, state
lives under `core.data_dir`, and settings live in `config.yaml`.

```mermaid
flowchart TD
    form["Wrike request form<br/>gnoto wrike writes the job file"] --> start
    new["gnoto new, then job.yaml<br/>filled in by a person, or gnoto start<br/>with the values as arguments"] --> start
    start["gnoto lint, then run<br/>same checks and submission for both routes"] --> code
    code["Code at the job's commit<br/>read-only copy, fetched with git on the login node<br/>IMAGE and lock.yaml pin the gnoto image, tool images and databases"] --> compute
    subgraph job["The job, on Slurm or locally"]
        compute["Compute<br/>core tables, always runs"] --> present["Present<br/>dashboard pages, no cloud needed"]
        present --> publish["Publish<br/>S3 and Globus, skipped if unset"]
    end
    compute --> record["record.yaml<br/>commit, input checksums, every parameter<br/>published with the results"]
    record -. "gnoto run record.yaml repeats the run exactly" .-> start
    config["config.yaml<br/>where it runs and where results go"] -.-> publish
    style compute stroke-width:3px
```

Both routes end in the same job file and the same submission. Compute is
highlighted because it's the only stage that makes results. The dashed line shows
that settings reach Publish but not Compute. Settings also choose the scheduler,
but not what the job calculates. `slurm.max_cpus` and `core.nextflow_config` are the
settings to watch, as covered under "What same output means" and "Configuration".

**The job's three stages:**

- **Compute:** composition tables and the feature table. These are results, so
  they always run, and a run whose feature table can't be built has failed.
- **Present:** the dashboard pages, written into `results/`. These need no cloud
  account.
- **Publish:** S3 and Globus. These are skipped when unset. The deliverables zip holds
  everything: the reads, as zero or more sets of raw, decontaminated and cleaned FASTQs,
  and the results, the dashboard's HTML files included. It's kept in exactly one place:
  on Globus for a pipeline named in `globus.pipelines`, by default taxprofiler and
  biobakery, when Globus is set up; otherwise on S3 beside the dashboard; otherwise in the
  run directory. S3 also serves the dashboard pages and pruned results as a browsable
  site, at an address with a random token in it, and a zip on Globus is reached through
  that dashboard's Get the data.

**Repository layout:**

```text
gnoto                 launcher: a small sh script
IMAGE                 the gnoto image's address, by digest
COMPAT                the version cache's compatibility number, which sets the floor
CHANGELOG.md          release notes, shown by gnoto upgrade
host/                 host helper, the stand-in, and allowed/, the host commands per backend
lib/                  entry point in the image, argument parser, settings loader, gnoto
                      config and config/, which declares each config.yaml section, job
                      runner, run state, parameters, scheduler and container calls, helpers
pipelines/<name>/     definition, options.yaml, lock.yaml, resources.config (its resource
                      requests), containers.config, stable-files, selftest.yaml and
                      selftest/, the reference copies of its fixture jobs' core tables,
                      and taxprofiler's database.csv
pipelines/*.yaml      databases.yaml and references.yaml, which the pipelines share
pipelines/lock.sh     writes containers.config and lock files' databases, and checks every
                      image is named by digest
workflows/, modules/  Nextflow code
steps/                compute steps: samplesheets, region detection, tables, reference builds
present/              dashboard templates and rendering
service/wrike/        API helpers, tasks, gnoto wrike, the listener, config wrike
service/aws/          CloudFormation stacks (IAM user, S3, SQS), Lambdas, CloudFront function,
                      IAM policies for a site's own setup, S3 and SQS helpers, config s3 and sqs
service/systemd/      unit templates and config systemd
service/globus.sh     config globus and its checks
service/access.sh     Get the data: the listener's Globus grant to a dashboard's reader
service/publish.sh    publish step: S3 upload, the Globus copy, the progress page on S3
service/expire.sh     daily expiry check, extend, and the teardown remove shares
service/daily.sh      what the units run: the daily timer, the poll scan, heartbeats
images/               recipes for the images gnoto builds; publish.sh, which publishes them
                      and the copies mirrors.txt lists to GHCR
test/                 helper tests with stub commands, and the Slurm and Apptainer test bed
docs/, mkdocs.yml     the docs site, cmmr.github.io/gnoto, with requirements-docs.txt. Its
                      guides are for people setting gnoto up, and design.md,
                      decisions.md, migration.md and fixtures.md stay the developers'
.github/workflows/    CI: images.yml publishes the images, checks.yml runs the release
                      checks, docs.yml builds and publishes the docs site, and the
                      release workflow comes in phase 8
README.md             what gnoto is, what it solves, and the install steps
```

One repo holds everything, so a commit pins everything at once. Pipelines have no
`_01` numbering, because release tags do that job. One tag versions all the
pipelines together, so two versions can hold identical `ampliseq` code. That's
harmless, because `gnoto selftest --dev` shows which pipelines' core tables changed.

Nothing else at the top of an install starts with a lowercase `c`, so `config.yaml`, the
file people open there most, tab-completes from `c`.

## Host and image

Users install only Apptainer. Everything else comes in a pinned `gnoto` image or
is already part of the cluster.

| Where it runs | Tools | Who provides it |
| --- | --- | --- |
| `gnoto` image | Bash 5, coreutils, gawk, sed, grep, find, diff, `ps`, tar, gzip, pigz, lbzip2, zip, unzip, `jq`, `yq` (mikefarah's Go version), `curl`, `openssl`, `flock`, `git`, AWS CLI, `globus-cli`, Java, Nextflow | The image |
| Host | Slurm client, systemd, `sh`, Bash and basic Unix tools | The cluster |
| Host | Apptainer | The cluster, or the user through the [unprivileged install](https://apptainer.org/docs/admin/main/installation.html) |

```mermaid
flowchart LR
    subgraph host["Host"]
        launcher["gnoto launcher<br/>small sh script"] --> helper["Helper<br/>runs allowed commands, returns the output"]
        helper --> real["Slurm, Apptainer, systemd<br/>the real commands"]
        real --> tasks["Tasks on compute nodes<br/>outside the image, in tool containers"]
    end
    subgraph image["gnoto image"]
        scripts["gnoto scripts<br/>from the cache, at the job's commit"] --> standins["Stand-in commands<br/>sbatch, squeue, scancel, sinfo, sacct,<br/>apptainer, systemctl, loginctl, ssh"]
        nextflow["Nextflow and Java<br/>pinned by the image"] --> standins
        tools["jq, yq, awk, git, AWS, Globus<br/>and the other command-line tools"]
    end
    launcher -- "apptainer exec" --> scripts
    standins <-- "named pipe" --> helper
```

Only scheduler, container and systemd calls leave the image.

Slurm can't move into the image. Its client has to match the cluster's version,
config and munge socket, so
[binding it into a container](https://support.schedmd.com/show_bug.cgi?id=17024)
needs site-specific paths. A Nix-built image also lacks the system libraries those
host binaries expect.

**How a command runs:**

1. The `gnoto` launcher starts the helper on the host, then runs the real command
   inside the image with `apptainer exec`.
2. Inside the image, the Slurm, Apptainer and systemd commands are stand-ins. Each
   passes its arguments to the helper through a named pipe.
3. The helper runs the real command on the host, from an allowed list only, and
   returns its output and exit code.

**What that covers:**

- **Nextflow:** it runs in the image, and its `sbatch` calls go through the
  stand-in. Slurm then starts each task's `.command.run` on a compute node,
  outside the image, where it uses the host's Apptainer.
- **Step tools (vsearch, gotree, rbiom):** their `apptainer exec` calls also go
  through the helper, so containers never nest.
  [Nesting often works, but only with non-setuid installs](https://apptainer.org/docs/admin/main/user_namespace.html).
- **AWS and Globus:** these need only network and files, so they run in the image.
- **systemd:** the units start the launcher, and `config` reaches `systemctl`
  through the helper.

**Rules that follow:**

- **Same paths inside and outside.** The install directory, `core.data_dir`,
  `core.db_dir`, `core.input_roots`, `globus.dir` and `apptainer.binds` are bound at their
  host paths, and `lint` checks this. Apptainer won't start with a missing path, so a path
  in `apptainer.binds` has to be on every machine gnoto runs on, while one in
  `core.input_roots`, or `globus.dir`, which is bound only with Globus on, is left out on a
  machine without it. `apptainer.binds` is for what those settings don't cover, such as
  FASTQs only command-line jobs read. `lint` names each path, and its check of the compute
  nodes looks for both settings' paths.
- **Code stays out of the image.** It's bound in from the version cache, so a
  script change needs no new image.
- **Clean environment.** Jobs enter the image with `--cleanenv`, so host variables
  can't change what they do. Step containers get the same treatment: `lib/containers.sh`
  runs every `apptainer exec` with `--cleanenv --no-home`, sets `LC_ALL=C.UTF-8` and
  `TZ=UTC`, and binds only what the step needs. The helper submits `sbatch` with a fixed
  environment. Nextflow already starts task containers with an empty environment and no
  home directory. The `gnoto` image sets `LC_ALL=C.UTF-8` and `TZ=UTC` itself. Without
  `TZ`, a job's clock would follow the host's `/etc/localtime`, which Apptainer binds by
  default. The image needs no locale archive, because nixpkgs' glibc installs C.UTF-8
  compiled into its own `lib/locale`. `gnoto-rbiom`, built on Ubuntu, has C.UTF-8 already.
- **Pinned tools.** Each commit's `IMAGE` file names its image, so a re-run gets
  the same awk, `jq` and Nextflow. `IMAGE` is a plain one-line file because the
  `sh` launcher has to read it before it can use `yq`.
- **Bootstrap settings.** Before it can start the image, the launcher also needs
  `core.data_dir`, `core.db_dir`, `core.input_roots`, `apptainer.enabled`,
  `apptainer.bin_dir`, `apptainer.binds`, `slurm.enabled`, `slurm.bin_dir`, `slurm.conf`, `globus.enabled` and
  `globus.dir`. It reads just those
  with a small awk that accepts only `key: "value"`, `key: true` and `key: false` lines
  under their section, and `lint` checks with `yq` that both parsers agree. It puts the two
  bin directories first on the `PATH` the helper runs commands with, and sets `SLURM_CONF`,
  so gnoto works from a shell that hasn't loaded a site's Slurm module. Slurm's two count
  only when `slurm.enabled` is `true`. Without `config.yaml`, or for a setting it leaves
  unset, the data directory is `<install>/data` and both commands come from `PATH`. The
  launcher stops if it can't find `apptainer`, or if `apptainer.enabled` is `false`. It pulls the image to a temporary name in `<data_dir>/images/` under a lock, then renames
  it.

Apptainer needs
[unprivileged user namespaces or a setuid install, plus FUSE](https://apptainer.org/docs/admin/main/installation.html).
Tasks already run in Apptainer, so this adds no new requirement.

**Fallback.** If Nextflow misbehaves in the image, gnoto downloads Java and
Nextflow into `core.data_dir`, and the helper runs them on the host. Users still
install nothing beyond Apptainer.

**Other schedulers and runtimes.** gnoto supports Slurm and Apptainer first, and the
README says so. Wider support is planned for later, and each addition should be new code
rather than a rewrite:

- **One place for each.** Scheduler calls (submit, query, cancel, and how a job ended)
  go through `lib/scheduler.sh`. Container calls (exec and pull) go through
  `lib/containers.sh`. Apart from the launcher, the helper and the systemd templates, no
  other script names `sbatch` or `apptainer`.
- **The helper's allowed list is data.** The stand-in names come from one list per
  backend, so supporting `qsub` or `podman` adds entries, not code.
- **Nextflow covers its own part.** Config chooses its executor and container engine, so
  pipeline resource requests stay generic: CPUs, memory and time, with no partition or
  `clusterOptions`.
- **A section picks the backend.** Each backend has a section of its own in `config.yaml`
  for its paths and limits, as `slurm:` and `apptainer:` do now, and its `enabled` says
  whether it's in use. Jobs go to Slurm when `slurm.enabled` is `true`, and run on this
  machine otherwise. `apptainer.enabled` picks the container engine. Two schedulers or two
  engines on at once is an error. `gnoto config <backend>` asks for a backend's settings,
  suggesting what the launcher finds on `PATH`.
- **Jobs on this machine run detached on the host.** A process started inside the image
  would lose the image, and the helper, when the command that started it ended. So `run`
  and `start` queue the job in the launcher's private directory, and once the image has
  exited, the launcher starts it with `setsid nohup` as another run of itself, which only
  ever runs a gnoto job. The job and its followup run one after the other in that one
  process, and `status` checks it by host and process ID. Its tasks run under Nextflow's local executor,
  capped at the machine's CPUs and memory. A job one of gnoto's systemd units starts, from
  a request, goes in a scope of its own through `systemd-run --user --scope`, because
  systemd stops every process in a unit's cgroup when the unit ends.

Some parts already assume neither: images are OCI, `status` reads state files, and
cancelling uses a cancel file.

## Installing and upgrading

Users install from a release tarball, an asset we build ourselves rather than
GitHub's source archive. An asset can have a fixed name, which gives a permanent
[latest-release URL](https://docs.github.com/en/repositories/releasing-projects-on-github/linking-to-releases).
It can also have a published checksum, because
[source archive bytes can change](https://docs.github.com/en/repositories/working-with-files/using-files/downloading-source-code-archives).

The README's install section:

```bash
curl -fsSL https://github.com/cmmr/gnoto/releases/latest/download/gnoto.tar.gz | tar -xz
gnoto/gnoto lint
```

gnoto needs no configuration to start. With `apptainer` on `PATH`, it keeps its data in
`<install>/data` and runs jobs on the machine it's started on. Without Apptainer it stops and
says to put it on `PATH` or run `gnoto init --apptainer=/path/to/apptainer`. That writes a
`config.yaml` holding only an `apptainer` section that says where it is, runs nothing in the
image, and refuses if there's a `config.yaml` already. A later version can take another
container engine in place of `--apptainer`. `gnoto config` lists the other sections, and
`gnoto config slurm --on`, for one, adds Slurm with what it finds: its commands and
`SLURM_CONF` from the launcher's `PATH`, and its default partition and limits from `sinfo`.
`gnoto config slurm --max_cpus=32`, given a setting, adds it the same way, with that setting
in place of what's found.

Pinned installs swap `latest/download` for `download/v1.2.0`, with
`gnoto.tar.gz.sha256` beside each asset. On every version tag, a GitHub Actions job
creates a draft release, builds the asset from `git archive` plus a `VERSION` file holding
the tag and commit, uploads it with its checksum, and only then publishes the release.
GitHub's `latest` URL
[skips drafts](https://docs.github.com/en/rest/releases/releases#get-the-latest-release),
so a failed upload never reaches users. The release checks run in CI on `main`, before
anyone tags.

**First run.** The first command pulls the image named in the tarball's `IMAGE`. It
records the tarball's commit, from `VERSION`, as the current release in
`<data_dir>/current`, and fetches that commit into `versions/` with the image's `git`. So it
takes a while. `curl` and `tar` are needed only for the download.

**A git clone works the same way.** Its first command records the clone's `HEAD` as the
current version, which must be on its repository, and fetches it like any other version.
After that, `git pull` changes nothing that runs, and `gnoto upgrade` moves it on. Until the
first release, that's how CMMR's cluster is installed. A directory that's neither a release
nor a clone has no version to start from, and its first command says to choose one with
`gnoto upgrade <version>`.

**The install directory's launcher and `config.yaml` are the only files there that gnoto
uses.** Every command runs from
the current release's copy in `versions/`, so the tarball's other files are never run, and
editing them changes nothing. The install directory's launcher is never upgraded. It only
reads its bootstrap settings, finds the current release, and hands over to that release's
own launcher. Its other files run only to fetch the current release when it has no copy
yet, as the first command does, for `gnoto upgrade` then, and under `--dev`, which runs
them as they stand for development.

**Upgrading.** `gnoto upgrade [version]` fetches the version's commit into
`versions/`, the same way a job fetches its commit. Without a version, it's the newest
release, the `v<major>.<minor>.<patch>` tag with the highest number, and until there's one,
`main`'s current commit. It shows the release notes between the current release and the new
one, from `CHANGELOG.md` in the new release, which say which pipelines' results changed, or,
until there's a `CHANGELOG.md`, the commits the new version adds and leaves out. Without
asking, it rewrites `<data_dir>/current` to name the new commit, by writing a temporary
file and renaming it. Then it hands over to the new version's `lint`,
which reports units whose templates changed and drift between the Wrike form and the new
`options.yaml`. When run as the units' account on their recorded host, it also restarts
gnoto's systemd units. Otherwise it prints the command for that account to run.

- **Nothing is overwritten,** so a running command or job keeps the code it started with.
- **Going back is a pointer move:** `gnoto upgrade 1.1.0` makes that release current again.
- **Only unpinned names change:** after an upgrade, plain `ampliseq` means the new release
  for jobs created afterward.

## Configuration

Settings and secrets live in `config.yaml` in the install directory, which is gitignored
from the start. It's kept minimal, so opening it shows what's in effect: gnoto runs without
it, with every setting at its default, and it holds only the sections a site has added.
`lib/config/<section>.sh` declares each section: its settings, their types and defaults, the
question `gnoto config` asks for each, and how to find a better suggestion, such as from
`sinfo`. Each version carries its own declarations, so they live under `versions/` like the
rest of the code, and a setting missing from `config.yaml` takes that version's default.
`lint` reports the settings an upgrade added.

`gnoto config` prints each section and what it's for, one per line:

```text
core       Where gnoto keeps its runs, caches and databases, and for how long
apptainer  Where Apptainer is, and the paths containers must see
slurm      Run jobs on a Slurm cluster, rather than on this machine
wrike      Take job requests from a Wrike form, and report each job's progress there
aws        The AWS account that S3 and SQS use, and gnoto's access keys there
  s3       Publish results through S3 and CloudFront
  sqs      Take Wrike's webhook and Globus access requests through SQS
globus     Deliver results through a Globus guest collection
systemd    Install the units that expire results, scan Wrike and listen to SQS
```

`s3` and `sqs` are subsections of `aws` in `config.yaml`, each with its own `enabled`, and
`gnoto config` takes them by their own names. `systemd` is a step with no section of its
own, as "Configuring integrations" says.

`gnoto config <section>` asks for each of the section's settings, suggesting what its
declaration finds, or else the current value. Given settings as arguments, as in
`gnoto config slurm --max_time=48.h`, it sets those and asks nothing, so a script can run
it. Each is checked as an answer would be, an empty value clears one, and a key the section
doesn't declare is refused, with the ones it does. A list, such as `apptainer.binds`, is
comma-separated in one value, which replaces what it held, or with `--add`, adds to it, as
in `gnoto config core --add --input_roots=/data/reads`. An item it has already isn't added
again, and `--add` refuses a setting that isn't a list. `--on` and `--off` set the section's `enabled`, alone or with
settings, and are the only way to set it. When `config.yaml` doesn't have the section yet,
any of these adds the whole section, with the answers, or with the settings given and
suggestions for the rest, and only that section. A new section is on unless `--off` is
given. A secret given as an argument stays in the shell's history, while one typed at the
prompt isn't shown. `gnoto config slurm --probe` checks every compute node instead, as the
notes on nodes gnoto's jobs avoid say, and writes nothing to `config.yaml`.

Each section but `core` starts with `enabled`, so a section can be set up but not used. A
section is on only when `enabled` is `true`, and code that uses a section checks that first.
`apptainer` is the exception: it's on unless it says `false`, because it's the only container
engine so far, so `gnoto config apptainer --off` refuses. `core` is always on.

On a cluster, `gnoto config slurm --on` and then `gnoto config apptainer` might leave:

```yaml
# This install's settings. gnoto config lists the sections, and adds or changes one.

slurm:
  enabled: true
  bin_dir: "/opt/slurm/current/bin"
  conf: ""
  partition: "main"
  account: ""
  max_cpus: 32
  max_memory: "900.GB"
  max_time: "168.h"
  job_time: ""
  min_tmp: "50.GB"

apptainer:
  enabled: true
  bin_dir: "/opt/apptainer/bin"
  binds: "/data"
```

Strings are double-quoted, and `enabled` is `true` or `false`, so the launcher's awk can read
its bootstrap settings. An answer replaces the value on its line and keeps the line's comment
in its column, and a key the section lacks goes at its end, so hand edits survive. The image
can't check a host path, so those answers are taken as given.

1. **It's read with `yq`, never sourced.** A stray command can't run on every
   compute node, and the loader decides what gets exported. The launcher's eight
   bootstrap settings are the one exception, as covered under "Host and image". `lint`
   reports a syntax error with its line number. The current release's `lint` also flags
   an unknown key as a likely typo, but no other version does, as covered under
   "Compatibility".
2. **Settings become shell variables inside the code.** `core.data_dir` becomes
   `DATA_DIR`, and every other section's keys take the section as a prefix:
   `slurm.max_cpus` becomes `SLURM_MAX_CPUS`, and `wrike.api_token` becomes
   `WRIKE_API_TOKEN`.
3. **Secrets are never exported.**
   [Apptainer passes host variables into containers by default](https://apptainer.org/docs/user/main/environment_and_metadata.html),
   so an exported AWS key would reach every third-party tool. Small `aws` and
   Wrike wrappers pass secrets to the one call that needs them.
4. **`lint` checks the file's safety.** The mode must be 660, so its group can read
   and write it and nobody else can, and the file must not be tracked by git.
   `generated.yaml` gets the same mode and group. `lint` and the README note that every
   member of that group can use the bot's Wrike token and the AWS keys.
5. **Nothing here can change results.** Image addresses live in the repo at each
   commit, not here. `core.nextflow_config` is the one escape hatch, besides the CPU
   limit covered under "What same output means". The record holds a SHA-256 of its
   contents, and `run_state.json` holds the full text, which can contain site paths. A
   re-run uses its own site's setting and never applies the recorded one. `lint` warns on
   any setting in it that could change results, such as `params`, `container`,
   `process.ext`, `env`, `cpus`, `beforeScript`, `containerOptions` or
   `apptainer.runOptions`. It checks the resolved
   config, so an `includeConfig` can't hide one. `lint` fails if `$NXF_HOME/config`
   exists, because Nextflow loads that file into every run, and gnoto launches Nextflow
   from the run directory so that no stray `nextflow.config` is loaded.

**Machine-written values go in a second file.** `config` writes the site's answers into
`config.yaml`, but Wrike object IDs, custom field and status IDs, `RUN_ID_SALT`, the
webhook's secret and the outputs of any stack it deploys go to `<data_dir>/generated.yaml`,
with the same mode and group as `config.yaml`, so every group member can read both. A value
in `config.yaml` wins, and an empty one, as a new section holds for what it leaves to gnoto,
doesn't hide what `generated.yaml` says. A setting declared with no question, such as
`wrike.webhook_secret`, is never asked for, and a new section doesn't write it: `config sqs
--deploy` or `config wrike` makes a random secret the first time either needs one, and a
site whose own Lambda already has one sets it in `config.yaml`. Losing the salt loses no
results, because the output location can still be listed to find them.

## The command line

The `gnoto` launcher dispatches every command. `new`, `lint job.yaml`, `run`, `start` and
`publish` run from the version the job names, and `resume` from the run's own. Every other
command, `status`, `cancel`, `extend` and `remove` included, runs from the current release,
named in `<data_dir>/current`. A command reaches another version in two steps: the current
release resolves the version and fetches it, then the launcher hands the same command to
that version's launcher once the image exits, as "Versions and the code cache" says.

| Command | What it does | Changes anything? |
| --- | --- | --- |
| `gnoto init --apptainer=<path>` | Writes a `config.yaml` holding only `apptainer.bin_dir`, without needing Apptainer on `PATH` or starting the image. Refuses if `config.yaml` exists | Writes one file |
| `gnoto lint` | Checks `config.yaml` and every configured integration | Only temporary test files. As the first command, it also pulls the image and records the current release |
| `gnoto lint [--deep] [--dev] [--yes] job.yaml` | Checks a job file, its samples and its databases. `--deep` computes every database's full digest. `--dev` checks it with the install's own files. `--yes` accepts a database download | Only if you accept a database download |
| `gnoto lint [--yes] --inputs=<dir> record.yaml` | Checks a record for an exact re-run, finding its inputs under `<dir>` | Only if you accept a database download |
| `gnoto config [<section> [--on\|--off] [--add] [--<key>=<value> ...] [--dry-run] [--yes]]` | Lists the sections. Given one, asks for its settings and writes them. Given settings as `--<key>=<value>` instead, writes those without asking, and with `--add`, adds to lists rather than replacing them. `--on` or `--off` turns it on or off. A new section is added whole, with what's given and what's found for the rest, and on unless `--off` is given. An integration's step then does its one-time setup, safe to repeat, after showing its plan and asking. `--dry-run` stops after the plan, and `--yes` answers for a script; either alone, for a section that's there, runs only its step | Yes, after showing the plan |
| `gnoto config s3\|sqs [--deploy] [--dry-run] [--yes]` | From a terminal, asks what S3 or SQS needs, offering what the AWS account has: the profile to deploy with, the region, and for S3 the bucket, the domain and its certificate. `--deploy` asks none of it and takes what `config.yaml` holds. Either lists every setting it's about to apply and the stacks it creates or updates, and asks to go ahead, yes by default, then writes the answers, the `aws` section's included, and deploys. `--yes` answers for a script, and `--dry-run` stops after the list. `--on` and `--off` write what to fill in, and deploy nothing | Yes, after listing the settings and asking |
| `gnoto config systemd [--move] [--dry-run] [--yes]` | Installs gnoto's units as user units of this account, with linger. `--move` moves them to this host or account | Yes, after showing the plan |
| `gnoto config slurm --probe` | Checks every compute node the partition is starting jobs on with a small Slurm job pinned to it, waiting up to an hour for busy ones | Only the list of nodes gnoto's jobs avoid |
| `gnoto status [--all] [uid]` | Reports integration health, and running and recent jobs, leaving out those whose results were removed unless given `--all`. Given a uid, shows that run in detail | No |
| `gnoto new ampliseq[@ref] [--dev] [--<key>=<value> ...]` | Prints a job file, with any values given, for redirecting to a file | No |
| `gnoto run [--debug] [--dev] [--yes] job.yaml` | Lints, then submits the job. `--debug` keeps the whole run directory for a while. `--dev` runs the install directory's own files. `--yes` accepts a database download, which the job then waits for | Yes |
| `gnoto start ampliseq[@ref] [--debug] [--dev] [--yes] [--<key>=<value> ...]` | `new` and `run` in one step: makes the job file from its arguments, then lints and submits it | Yes |
| `gnoto run [--debug] [--yes] --inputs=<dir> record.yaml` | Re-runs a recorded job exactly, at its commit, with its parameters and its inputs found under `<dir>` | Yes |
| `gnoto wrike [task_id]` | Starts that Wrike task if it's waiting. Without a task ID, runs the reconciliation scan: starts every waiting task in gnoto's folder, removes runs whose task is gone, copies Expiration dates and reactivates a suspended webhook | Yes |
| `gnoto publish <uid>` | Runs Present and Publish again for a run whose Compute finished. Safe to repeat | Yes |
| `gnoto cancel <uid>` | Cancels a job | Yes |
| `gnoto resume [uid]` | Resumes a failed or cancelled run at its own commit through Nextflow's `-resume`, reusing every task that finished. Without a uid, lists the runs that can be resumed | Yes |
| `gnoto extend <uid> <YYYY-MM-DD\|never>` | Keeps a run's results until that date, or for good | Yes |
| `gnoto remove [--yes] <uid>...` | Deletes the results of one or more runs now and keeps their records, after one prompt listing them all. `--yes` skips the prompt, as the listener and the reconciliation scan do | Yes, after confirming |
| `gnoto prune [--yes]` | Removes cached versions and images that no running or waiting job uses. `--yes` skips the prompt | Yes, after confirming |
| `gnoto upgrade [version]` | Fetches a version into `versions/`, the newest release when none is given, or `main` before there's one, shows what changed, then makes it current and runs its `lint`, without asking | Yes |
| `gnoto selftest [--dev] [--yes] [pipeline ...]` | Runs the fixture jobs from [fixtures.md](fixtures.md) that each pipeline's `selftest.yaml` lists, and compares their core tables with the reference copies the current release carries. `--dev` runs the install's own files and compares them with the last release's instead. `--yes` accepts fetching the databases and fixtures the jobs need | Only its own runs, and any fetch you accept |
| `gnoto exec [--dev] <command>` | For development: runs any command in the image, with the stand-ins on `PATH`, at the current release or, with `--dev`, from the install's own files | Whatever the command does |

**Arguments.** Every command takes them the same way, as GNU tools do: `--<key>=<value>`,
or `--<key> <value>`, which the docs and examples leave aside. A value can be empty or hold
spaces and `=`, but after a space it can't start with `--`. A command's own flags, such as
`--debug`, `--yes`, `--on` and `--off`, take no value, and every other option takes one, so
a boolean is written `--x=true`. A key given twice is refused. `lib/args.sh` parses them
for every command in the image, and the launcher applies the same rules to `gnoto init`.

**Hints name the launcher.** The install directory usually isn't on `PATH`, so a message
that tells the user to run a gnoto command names the launcher the way that user can run it,
and the command runs as written: `gnoto` when that's what `gnoto` on their `PATH` runs,
through a link or not, and otherwise the install directory's launcher by its absolute path,
quoted for `sh` if it needs to be, as in `Follow it with: /opt/gnoto/gnoto status k3f9a2qx`.
The launcher works this out on the host, from the `PATH` it was started with, and passes it
into the image as `GNOTO_LAUNCHER`, and every hint is written with `gnoto_command` from
`lib/utilities.sh`. A message a job stores in its run's state, which `status` shows later,
names it as the job's user runs it. Usage text and the docs keep the plain `gnoto`, as do
the comment at the top of a job file, which is published with the results and passed on,
and the pages, which hold no site path: on the progress page, a run's message has the
launcher's path turned back into `gnoto`.

**`lint`.** Each check prints OK, WARN or FAIL, and any FAIL gives a non-zero exit
code. Before `config` has run, `lint` reports what's missing as a WARN that says which
`config` step to run, so a correct `config.yaml` passes its first `lint`. An integration
whose settings are only partly filled in is a FAIL that says what to add.

- **Local:** Apptainer version, the image pull, file modes, and that
  `core.data_dir`, `core.db_dir` and `globus.dir` are writable and visible to
  compute nodes, and that `flock` works on `core.data_dir` from both a login node and the
  compute nodes. Lustre, for one, needs its `flock` mount option. Every node the
  partition is starting jobs on is checked, since one node missing a mount fails each
  task Slurm puts there, as the notes on nodes gnoto's jobs avoid say. `lint` asks each node over `ssh`,
  and where `ssh` reaches none, sends a small Slurm job to each node with CPUs free now,
  so it never waits for a node to free up. The busy nodes it couldn't check are a WARN
  that points to `gnoto config slurm --probe`. `slurm.min_tmp` is written as Nextflow
  writes sizes.
- **Settings:** an unknown key, as a likely typo; the launcher's reading of its
  bootstrap settings, which it passes into the image, against `yq`'s; `$NXF_HOME/config`;
  and `core.nextflow_config`'s risky settings. Inside the image, a group that Apptainer's
  user namespace doesn't map shows as `nobody`, so group checks compare only mapped groups.
- **Scheduler:** `sinfo` responds, and when it doesn't, the message says Slurm's module may
  not be loaded, or that `slurm.bin_dir` and `slurm.conf` should be set. The partition
  exists, `slurm.job_time` fits within its limit, and `slurm.max_cpus`, `max_memory` and
  `max_time` are set, as Nextflow writes them. A `slurm.max_time` under a task's plain
  time request, such as HUMANN_PROFILE's 48 hours, is a WARN, because the limit cuts that
  task short. A request in `pipelines/<pipeline>/resources.config` or a workflow's own
  `nextflow.config` marked `// fixed` is a CPU count the results depend on, and a
  `slurm.max_cpus` below it is a FAIL. Without Slurm, a WARN says when it's on the machine
  but off.
- **Wrike:** the token works, the account's license can create tasks, which
  Collaborator, Contributor and Viewer licenses can't, the request form matches
  `options.yaml`, and the webhook's state.
- **S3:** identity, bucket access under the run prefix, and that `results_base_url`
  serves a test file uploaded there, including a directory page.
- **SQS:** identity, queue access, and how many messages are waiting.
- **Globus:** `globus.pipelines` names pipelines, the dashboards' app and Get the data's
  address are set, with S3 and SQS, and the address answers a test request; the run folder
  can be written, the client can manage the collection's permissions, no anonymous or
  all-users permission opens the run folder, anything above it or any run in it, which is
  a FAIL, and how many runs are shared and with how many identities, a WARN from 900 of the
  1000 permissions a collection holds. `config globus` also checks, once, that the client
  can share a test folder with an identity and take it back.
- **systemd:** where the units are and whether they're running, and a unit whose
  template this version changed, as after an upgrade. Without the daily timer, a
  job's `lint` warns that its results won't expire.
- **Form requests:** with Wrike on, `core.input_roots` is set.

**`status`.** A health block comes first, then the jobs. The health block runs no
checks itself: the daily timer runs `lint` and writes the results to a health file in
`<data_dir>/logs/`, beside the heartbeats, and `status` shows that file and its age. So
there's one set of checks, `status` is fast, and every user sees the same answer. For the
jobs, `status` reads state files rather than `squeue --user`, so it lists every user's
jobs and any upcoming expiries. Of the jobs that finished in the last 7 days, it leaves
out those whose results were removed, by `remove` or by expiry, and says how many it left
out; `status --all` lists them too. Each list's columns are as wide as their widest entry.

A job the state files show as running is checked against `squeue`, or `sacct` once it
has left the queue, by its job ID. It shows as "Lost" when Slurm has nothing running for
it, as happens when a job and its followup are killed together. `status <uid>` then
says why when it can tell, for a job or followup that died at launch (below).

**Jobs that die at launch.** Slurm creates a job's log as it starts the job, so a node
that can't reach the log's directory, such as one missing a mount, fails the job before
its script runs, with no log and nothing to explain it. Nextflow reports such a task
only as "terminated by the external system". gnoto recognises one by its state and its
missing log: a `FAILED` job, placed on a node, whose log was never created. The run's
message then names the task, the node and the job, and the node goes on the list of
nodes gnoto's jobs avoid. The followup does the same for a head job. `status` reports
the same for a lost run's head job and followup, but leaves the list alone, since the
run may be old and the node fixed since. A head job that does run, for a pipeline that
needs databases, checks that it can see `core.db_dir` before it starts work, and if it
can't, puts its own node on the list, by Slurm's name for it.

**Nodes gnoto's jobs avoid.** `<data_dir>/excluded-nodes` lists the nodes that failed a
check, one line each, with the date each was added and why. A node passes when it can see
and write `core.data_dir`, see `core.db_dir` and every path in `apptainer.binds` and
`core.input_roots`, and use
`flock` in `core.data_dir`, any of which fails every job Slurm puts there, and when its `/tmp` has `slurm.min_tmp` free, 50 GB
by default, since other jobs can fill it and tools inside a task write there. Lustre, for
one, needs its `flock` mount option. With Globus on, a node that can't write `globus.dir`
passes, since only a run published to Globus needs it, but `lint` and the probe warn of it.
Three checks ask the nodes Slurm is starting jobs on,
and leave out drained and down nodes, which would never run a check job:

- **Before each job,** `start` asks every node over `ssh`, 16 at a time, in batch mode with
  a 30-second limit, through the helper, so the host's keys and `known_hosts` apply. It
  asks the first 16, and where `ssh` reaches none of them, it checks nothing and says
  nothing, so a site without `ssh` to its nodes pays only for that first try.
- **`lint`** asks over `ssh` too, and where `ssh` reaches no node, sends a small Slurm job
  pinned to each node `sinfo` shows with a CPU and 200 MB free, so it never waits for a
  node. Jobs not finished within a minute are cancelled.
- **`gnoto config slurm --probe`** sends a job pinned to every node, and waits for busy
  ones, saying each minute which it's waiting for, for up to an hour. Jobs still waiting
  then are cancelled, and an interrupt cancels them all.

The command a node runs is `sh`, in single quotes over `ssh`, with nothing a csh login
shell would change. A node missing a mount shows CPUs free, since each job there fails at
once, and a check job that failed with no log fails the check the same way. A node that
fails goes on the list, with a WARN that names it, and a node that passes comes off, as
does one Slurm no longer has. Where `ssh` reaches some nodes, a node it can't reach fails
too, since that's a sign of a broken node; one whose check job never ran is a WARN. Jobs
that die at launch add their node too. Every `sbatch` gnoto makes, for a
head job, followup or fetch, and the `clusterOptions` that `site.config` gives Nextflow's
tasks, carry `--exclude` with the listed nodes that Slurm still has, since `sbatch`
refuses a name it doesn't know. When the list holds every node in the partition, a check
and a submission fail, saying so. Excluding a node changes only where a job runs.
The file is written under a lock, by any user of gnoto's group, like a run's state.

The listener and timers
write a heartbeat file in `<data_dir>/logs/`, so any user's `status` can report them,
although their systemd units belong to one account.

`status <uid>` shows one run in detail: its state and stage, its Slurm job IDs, its run
directory and log paths, the error message, and Nextflow's report on the failing task: its
command, exit status, output and error, where a tool's own message is. The end of
`.command.err` alone can be warnings, as taxpasta's was on the cluster, so that's shown
only when there's no report. The message gives Nextflow's cause, from its log when the run
aborted, or else from the report, because a run that lets its other tasks finish first
logs none.

```text
Integrations, checked by the daily lint 3 h ago
  slurm     ok    sinfo responding
  wrike     ok    Cluster Bot, webhook Active
  sqs       ok    0 messages waiting
  listener  ok    active for 12 days
  s3        ok
  globus    warn  read permission on /gnoto/ not found

Running
  K3F9A2QX  ampliseq@1.2.0   Running          2h 14m   Running the analysis.

Finished in the last 7 days
  M7QP4T2B  biobakery@1.2.0  Completed        Nov 2    https://...
  R2ZD8H6W  ampliseq@1.1.0   Failed           Oct 30   DADA2 removed every read
```

**`run` and `start`.** Each lints, checks the compute nodes over `ssh` (below), creates the
run directory, submits the job, prints the uid and exits. If S3 or Globus is configured, the job publishes to it and `status` shows the
link. Without either, the same dashboard pages and the deliverables zip stay in
`<data_dir>/runs/<uid>/`.

**The head job** is submitted with `--no-requeue`, because by default Slurm restarts a
batch job from the top after a node failure, over a run directory that's already in use.
Its time limit is `slurm.job_time`, which `lint` checks against the partition's MaxTime,
and `--signal=B:TERM@300` gives Nextflow five minutes to cancel its tasks before that
limit. It holds 2 CPUs and 8 GB, for Nextflow and for the steps that run in it, the
composition step's R included. The followup, with 1 CPU, 2 GB and two hours, runs whatever
happens, with `--dependency=afterany`, and cancels any task of the run Slurm still has.

Inside the head job, Nextflow and each step run in the background while the job waits,
so a SIGTERM, from Slurm or from the progress watcher, reaches them at once rather than
after they finish. Nextflow's own "Session aborted" cause goes into the run's message.
Nextflow runs with `-ansi-log false`, and with a `site.config` the job writes from
`config.yaml`: the executor, the partition and account, each task's limits from
`slurm.max_*` (or the machine's CPUs and memory without Slurm), and Apptainer's image
cache and binds. None of it changes what a task computes, and `core.nextflow_config`
comes after it.

**Cleanup on success.** The job copies its `job.yaml`, record and final state to
`history/<uid>/`, then deletes the Nextflow work directory and staged inputs. When Globus
or S3 is set, the job checks that the zip arrived, and with S3 the browsable pages too,
then deletes the whole run directory, `results/` included, since the zip holds everything
in it. Globus delivers only with S3, since a reader reaches a zip there through the
dashboard. Without S3, `results/` and the zip stay until they expire or `remove` deletes
them.

**Cleanup on failure.** A failed or cancelled run also copies its `job.yaml`, record and
final state to `history/<uid>/`, plus a short error summary that outlasts the logs. It
keeps what's needed to see what went wrong and to resume it: the job and record files, the
run's state, Nextflow's logs and trace, its work directory and `.nextflow/`, and the staged
inputs, which a resumed Nextflow needs unchanged to find its cache. Only the results that
Nextflow publishes again when it resumes are deleted at once. The rest goes at
`cleanup_utc`, `core.keep_run_days` after the run ended, 14 days by default.

**A failure after Compute keeps the results.** `run_state.json` records each stage as it
finishes. If Present or Publish fails once Compute has finished, the run keeps `results/`,
the zip and the record, as a run with no publishing does, and `status` shows "Publish
failed". `gnoto publish <uid>` submits Present and Publish again as a job, and is safe to
repeat.

**`--debug`.** `gnoto run --debug`, or `start`, keeps the whole run directory for
`core.keep_run_days`, whatever the outcome. The usual cleanup happens after that. The
daily timer does these delayed deletions, so without it nothing is cleared.

**Jobs run as the calling user,** so Slurm accounting and file ownership follow
that person.

**One group owns everything.** The group on `config.yaml`, or on the install directory
before there is one, is gnoto's group. `gnoto init` and `gnoto config` write `config.yaml`
in the user's own group, which suits a single user. To share an install, `chgrp -R` the install directory,
`core.data_dir` and `core.db_dir` to a shared group. gnoto reads the group whenever it sets
permissions: every file and directory it makes is group-readable and group-writable,
and directories get setgid so new files inherit the group. Every gnoto command and job runs under
`umask 002`. Before it exits, each job runs `chmod -R g+rwX` on what it leaves behind,
because a umask can't add permissions to files a tool creates with fixed modes. `lint`
reports any file with another group or without group read and write. The one exception
is the files in `versions/`, which stay read-only, as covered under "Versions and the
code cache". Teardown reports anything it couldn't delete.

**CLI jobs get a Wrike task when Wrike is configured.** `run` or `start` creates the task in
gnoto's folder, `wrike.folder`, before submitting. Its title comes from the job's `title`, its
description names the caller, and `job.yaml` is attached. With S3, its Results field holds
the run's address from submission, where the progress page follows the run.

- **Same behavior as a form request:** the uid comes from the task ID, so status
  updates, the results comment, expiry and deleting the task all work the same way.
- **No double submission:** the webhook still fires for the new task, but it's
  created directly in the `Running` status, which
  [task creation accepts](https://developers.wrike.com/reference/postfolderssingletasks.md).
  It's never waiting, so `gnoto wrike` passes it by. If the submission then fails, the
  task moves to `Failed`.
- **Wrike stays optional:** with no `wrike` section the uid is random. If Wrike is
  configured but can't be reached, the job is refused with the reason, so every
  job gets its task.

**`wrike`.** This is the form route's way in. A task is waiting when it sits in
gnoto's folder with the status `Submitted`, and has no run directory or history yet. For
each waiting task, `wrike` turns the task's answers into a job file and calls the same
lint and submit code as `run`. It reads each answer from the task's description, by the
`gnoto start` option its question names in brackets, as "Answers in the description"
under "Configuring integrations" says. A rejection sets the task to `Failed` with the reason in
a comment, which also takes it off the waiting list. Missing databases are fetched
without asking, and the job waits for those fetches to succeed. Given a task ID, it
handles only that task. Without one, it scans the folder. The `mkdir` guard on the run
directory means that two calls racing for one task submit it once.

- **With SQS,** the listener calls `gnoto wrike <task_id>` for each new task, so a
  request starts within seconds. It handles every event in a payload, because Wrike can
  send several at once, and deletes a message from the queue only after handling it.
- **In both modes,** a user timer runs `gnoto wrike` every `wrike.poll_minutes`, which
  is 5 by default, as a reconciliation scan. It starts waiting tasks, runs `remove` for
  runs whose task is gone, copies Expiration dates into `expiry/`, and reactivates the
  webhook if Wrike has suspended it, which `status` reports. Wrike suspends a webhook after
  repeated failed deliveries, and SQS drops messages older than its retention period, so
  SQS mode needs this too. Setting `poll_minutes` to 0 turns the timer off, and then a
  person runs `gnoto wrike` by hand.

**Wrike updates are side effects.** Once a job is submitted, its status changes and
comments are retried with exponential backoff on HTTP 429 and 5xx, as
[Wrike advises](https://developers.wrike.com/docs/errors-api-reference-v4.md). Wrike
allows 400 requests a minute per token. An update that still fails goes to a log that the
daily timer replays. Wrike updates never fail a stage or skip cleanup.

**`cancel`.** Slurm only lets the owner, an admin or an account coordinator cancel a job,
and form jobs run as the service account. So cancelling writes a cancel file in the run
directory, and the job's progress watcher, `present/progress.sh`, which also keeps
`progress.json` current, stops the job when it sees that file. Deleting a Wrike task runs
`remove`, which cancels the same way, so any group member can cancel any job. A job also
checks for a cancel file before it starts work, because a job still waiting in the queue
has no watcher yet.

**`resume`.** `gnoto resume <uid>` picks a failed or cancelled run up where it stopped,
through Nextflow's `-resume`: each task whose script and inputs haven't changed comes from
the run's cache rather than running again, and each Nextflow run inside a step, such as
biobakery's HUMAnN workflow, is resumed the same way. It runs in the run's own directory,
at the run's own commit from the version cache, with the job file and parameters the run
recorded. Site settings come from the current `config.yaml`, as for any job. It refuses a
run that's still going or that completed, a `--dev` run, one whose inputs are gone or have
changed size, and one whose cache is gone, and the head job fails one whose inputs no
longer match their checksums. A lost run, one Slurm has nothing running for, can be
resumed. The run's state keeps a list of its attempts, with each one's job IDs and how it
ended, and its status, expiry and cleanup times start over with the new attempt. Without a
uid, `gnoto resume` lists the runs that can be resumed. So that there's a cache to resume
from, a run that fails or is cancelled keeps `work/`, `.nextflow/` and its staged inputs
until `cleanup_utc`, `core.keep_run_days` after it ended.

The resumed head job skips each pre-process step its earlier attempt finished, whose files
and state it kept, because a step run again could restage its inputs with new timestamps
and miss the cache. It builds the parameters again, fails if they differ from the earlier
attempt's, and runs Nextflow with `-resume` and the session ID of the run's own earlier
Nextflow run, from `.nextflow/history`. A plain `-resume` would pick the last session in the
directory, which for taxprofiler is HUMAnN's.

**Expiry.** Results expire when gnoto's systemd timer is installed, with or without
Wrike. When a run ends, its followup turns `retention` into a removal time and writes it to
`<data_dir>/expiry/<uid>`, in UTC. The time counts from completion, so time spent queued
or running doesn't use up retention, and it's never earlier than completion plus
`core.expiration_notice_days`. Every run that keeps results anywhere, including only in
its run directory, gets a file, failed runs included. With Wrike, the daily check
comments on a task, mentioning its requester, once its removal time is
`expiration_notice_days` away. Without Wrike, `status` lists upcoming expiries.

The file is YAML, so later versions can add to it. `remove_utc` is when the run's results
go, and a failed or cancelled run's is `core.keep_run_days` after it ended, since it keeps
only what's needed to see what went wrong and to resume it. `cleanup_utc`, when there is
one, is when a `--debug` run's, or a failed or cancelled run's, work directory and staged
inputs go, also `keep_run_days` after it ended. An Unlimited run with `--debug` has a file
holding only `cleanup_utc`.

The daily check acts only on the `expiry/` folder, so its work grows with the runs still
waiting to expire, not with every run ever made. When a removal time passes, it runs the
teardown: it deletes the run's S3 results, Globus archive and local results,
leaves an expired page at the results address naming the run, its dates and its sample
count, and deletes the expiry file.

With Wrike, the task's Expiration date field mirrors the file, and Wrike's date wins:

- **Editing the date in Wrike** sends a `TaskCustomFieldChanged` webhook, and the
  listener rewrites `expiry/<uid>` to match at once. The poll timer's scan makes the same
  update, which covers polling mode and any webhook that didn't arrive.
- **The daily check** copies every date in gnoto's folder into its file before acting. That
  catches changes no webhook reported, such as Wrike's mass edits, which send none.
- **While gnoto's own write of a date waits to be replayed,** after Wrike couldn't take it,
  the expiry file is the newer, so no copy touches that run's file until the write lands.
- **Deleting a task** runs `remove`.

`Unlimited` writes no expiry file. `gnoto extend <uid> <YYYY-MM-DD|never>` writes the file
and, with Wrike, the task's date. `never` makes the run Unlimited by deleting the file, and
a date before the floor is refused. The daily check applies the same floor to dates edited
in Wrike. With no timer installed nothing expires, and `lint` warns about any job whose
`retention` isn't `Unlimited`.

**`remove`.** It runs the same teardown on demand, for one run or several named in one
command, after one confirmation prompt listing them. If a
job is still running or waiting, `remove` writes the cancel file and a `remove` marker and
returns at once, because deleting the run directory would also delete the cancel file.
The job's followup, which runs as the job's owner, does the teardown once the job has
ended, and `resume` refuses a run with the marker. A run nothing is running for any more,
which `status` shows as Lost, is recorded in history as its followup would have recorded
it, and removed at once. The record stays in `history/<uid>/`, so the job can be re-run
while its inputs exist. A Wrike task, if there is one, moves to `Expired`. A uid with no
run stops the command before anything is removed, a run whose results have already gone
needs nothing, and an expiry file left behind is deleted.

**Locking.** Every command that acts on one run takes that run's lock: `cancel`,
`extend`, `remove`, `publish`, the expiry check and the job's own cleanup. So an extension
can't land in the middle of a teardown. A run's lock is `.lock` in its run directory, and
in `history/<uid>/` once the run directory has gone. A teardown holds both, and moves the
run directory aside before deleting it, so a command that waited on the first finds the
run directory gone and takes the second. `prune` takes the cache lock exclusively, and
`run` holds it shared until the run's state names its commit, so `prune` can't delete a
version that a starting job has just resolved. A write that can't get its lock fails, and
never goes ahead unlocked.

## Job files

Three files define a run, and each has one author.

| File | Written by | Holds | Lives in |
| --- | --- | --- | --- |
| `job.yaml` | A person, starting from `new`, or `start` from its arguments | Pipeline and version, title, samplesheet, options | Anywhere, with a copy without paths in the run's results |
| `record.yaml` | `run` or `start`, and the job itself | Commit, input checksums, every resolved parameter | The run's results, published beside them |
| `lock.yaml` | The release process | Upstream commit, tool image digests, database digests | `pipelines/<name>/` in the repo |

**`job.yaml`** keeps gnoto's own settings at the top level, including options that aren't
upstream parameters, such as which reads a taxprofiler job delivers. A section named for
the pipeline holds the parameters passed to it, so `mergepairs_strategy` is
`ampliseq.mergepairs_strategy`. Comments sit on their own lines. `gnoto new ampliseq`
prints:

```yaml
# Check with: gnoto lint <this file>. Run with: gnoto run <this file>
pipeline: ampliseq@1.2.0

# Names the results
title: ""

# Tab-separated, no header: sample, fastq1, fastq2. Omit fastq2 for single-end.
samplesheet: ""

# 1 Month, 3 Months, 6 Months, 12 Months, 24 Months, Unlimited
retention: "3 Months"

# Passed to nf-core/ampliseq. Leave a value empty for gnoto's default.
# gnoto fetches the reference chosen here and passes it as local files.
# Any other ampliseq parameter can be added here as well.
ampliseq:
  # silva=138.2, greengenes2=2024.09, gtdb=R11-RS232, ...
  dada_ref_taxonomy: ""
  # silva=138, greengenes2=2024.09
  qiime_ref_taxonomy: ""
  # false, true
  picrust: ""
  # merge, concatenate, consensus
  mergepairs_strategy: ""
```

The section's keys and values are the pipeline's own, so the upstream documentation
describes them. A taxprofiler job has a `taxprofiler` section and a biobakery job has
a `biobakery` section, which work the same way.

**Planned: skipping HUMAnN's translated search.** HUMAnN is the slowest step of both
shotgun pipelines, and most of its time goes to DIAMOND's search of UniRef90 for the reads
that didn't align to a pangenome: one sample of 526 million reads spent 19 hours there on
16 CPUs. A job option will pass HUMAnN `--bypass-translated-search`, in a biobakery job's
section as a parameter of gnoto's workflow, and at the top level of a taxprofiler job,
whose HUMAnN step isn't part of nf-core/taxprofiler. It changes the results, so it's the
job's choice and the record keeps it, and the methods text says when the search was
skipped. Until it's built, `modules/humann.nf` passes HUMAnN a fixed set of arguments, and
the README names the flag as planned.

**Values as arguments.** `gnoto new` prints only the job file, so it can be redirected
anywhere, and its messages go to stderr. It takes any key of the file as
`--<key>=<value>`: `--title`, `--samplesheet` and gnoto's other options at the top, and
`--<pipeline>.<key>` for the pipeline's section, which takes its options and any parameter
in its schema:

```bash
gnoto new taxprofiler --title="wgs-mock taxprofiler" --samplesheet=mock.tsv \
    --taxprofiler.instrument_platform=ILLUMINA > job.yaml
```

Each value is written with its type: an option's as the `values` in `options.yaml` are, so
`--ampliseq.picrust=true` writes `picrust: true`, and a parameter's as its schema says, so
`--ampliseq.trunclenf=230` is a number. A `multiple: true` option takes several values
comma-separated, as `--ampliseq.exclude_taxa=mitochondria,chloroplast`. An empty value
leaves an option at gnoto's default. A relative `--samplesheet` is made absolute against
the current directory, as any path on a command line is, while a samplesheet written into
a job file by hand is relative to the file. A key that's neither an option nor a parameter
in the schema, a value an option doesn't offer, or one a parameter's type doesn't fit is
refused, with what's allowed. `lint` makes its other checks when the file runs.

`gnoto start` takes the same arguments, and `--debug` and `--yes` as `run` does, and runs
the job file they make at once, through the same checks and submission as `gnoto run`. The
file goes in the run directory as `job.yaml`, as `run`'s does.

**How values combine.** `pipeline.sh` sets defaults for the pipeline's parameters and
declares the keys gnoto owns, such as `input`, `outdir` and `metadata`. A job's section
overrides those defaults, and `lint` refuses an owned key. The merged set is what runs,
and it's what `record.yaml` stores in its pipeline section. The section is applied after
`pipeline.sh`, so where a default depends on a parameter the job sets, `pipeline.sh` reads
it from `GNOTO_JOB_PARAMS`, the section as JSON: ampliseq needs no 16S reference for a
job that gives `primer_fwd`, since it measures no region then, and biobakery names
EsViritu's database, `db:esviritu/v3.2.4`, only for a job that sets `run_esviritu: true`,
so `lint` checks for it and offers to fetch it only then.

`new` always writes a pinned version, even when asked for plain `ampliseq`, so a
later upgrade can't change what an existing job file means.

**`lint job.yaml`** checks that:

- required keys are filled, and every answer uses allowed characters and allowed
  values
- every key in the pipeline's section is a parameter that pipeline accepts at its
  pinned commit, with a value its schema allows. nf-core pipelines are checked against
  their `nextflow_schema.json`, and biobakery against its workflow's params. A key that
  `pipeline.sh` declares as gnoto's own, such as `input`, `outdir` or `metadata`, is
  refused. A key gnoto would measure, such as `primer_fwd`, is allowed, and measuring is
  then skipped, as on a re-run
- a parameter the schema marks as a path uses a `db:` name, so the record holds no site
  paths and the file is checked like any database
- no parameter comes from nf-core's generic or institutional groups, such as
  `custom_config_base` or `config_profile_*`, because those can load config from
  elsewhere at run time and undo the commit's pin. gnoto itself passes `custom_config_base`
  empty, because by default nf-core pipelines load nf-core/configs from its `master` branch
- every reference choice, such as `dada_ref_taxonomy`, has an entry in
  `pipelines/databases.yaml`. gnoto fetches and checks it like any database, then passes the
  files through the matching `*_ref_tax_custom` parameter, so ampliseq downloads nothing
  itself. ampliseq's own downloads have no checksum check, and some use plain `http://`
- the version resolves and is new enough to run
- the samplesheet parses, and every FASTQ exists, is readable and non-empty, and
  pairs correctly
- in the form route, every FASTQ's real path, after symlinks, sits under one of
  `core.input_roots`. Those jobs run as the service account, so without this a requester
  could publish files they can't read themselves. CLI jobs run as the caller and need no
  such limit, and `lint` fails if Wrike is configured without `input_roots`
- titles, sample names and uids each match one fixed pattern, checked before the value
  reaches a file name, an S3 key or the shell. `present/` also HTML-escapes every value it
  writes into a page
- every database is present, with an offer to fetch what's missing
- the disk has room

**`options.yaml`** lists the options gnoto offers for a pipeline: where each one sits,
at the top level or in the pipeline's section, and its allowed answers, default and help
text. A form answer can carry its own label, such as `Yes` for `picrust: true`. It
produces the skeleton, the keys a Wrike form's questions may name, as `gnoto start` takes
them, with the answers each takes, and the checks `gnoto wrike` makes. Other
parameters can still be added to a job file by hand, and `lint` checks them against the
pipeline's schema. Pipeline definitions read answers through `form_answer`, a helper that
returns an option's value whichever route set it, so they don't care where the answers
came from.

Each option has a `key`, `in` (`top` or `section`), `help`, `values`,
`labels`, `default`, `required`, `multiple` for an answer that can name several, and
`measured` for one the job measures when it's unanswered and records, such as
taxprofiler's `instrument_platform`. `section_help` gives the comments above the
pipeline's section. An option's answer goes to the run's state, where `pipeline.sh` reads
it. Any other key in the section is a parameter, applied after `pipeline.sh`'s defaults,
with one exception: a reference choice, such as `qiime_ref_taxonomy`, becomes the local
files `pipelines/databases.yaml` maps it to, as an option's does. A reference choice is
offered only once it has an entry there. A value naming one of gnoto's own files, such as
ampliseq's report abstract, is written `code:<path under the code directory>` and resolved
only in the params file Nextflow reads, so the record names no site path.

**`record.yaml`** is what makes a job re-runnable. It's the job file resolved: the same
keys, plus `schema`, the `repository` and `commit` the version resolved to, a pipeline
section that holds every parameter passed, `databases`, `outputs`, and `inputs` in place of
the samplesheet. A re-run reads it with the same code that reads a job file. Reference
choices appear as the local files gnoto passed, such as `dada_ref_tax_custom`. `inputs`
always comes last: it can run to thousands of lines, and the parts people read most sit
above it.

```yaml
schema: 1
pipeline: "ampliseq@1.2.0"
repository: "https://github.com/cmmr/gnoto"
commit: "<40 hex characters>"
nextflow_config_sha256: "..."   # only when core.nextflow_config is set
title: "PQ1234"
retention: "3 Months"

ampliseq:
  dada_ref_tax_custom: "db:dada2/silva-138.2/train_set.fa.gz"
  primer_fwd: "CCTACGGGNGGCWGCAG"
  pplace_tree: "db:pplace/v1/bac16s.newick"

databases:
  "db:pplace/v1": {files: 2, bytes: 87272859, tree_sha256: "..."}   # as lock.yaml pins it
  "db:site/own.fa": {files: 1, bytes: 1048576}                      # one no lock pins

outputs:
  - path: "<each file listed in stable-files>"
    sha256: "..."

inputs:
  - sample: "S1"
    run: "run_1"
    fastq1: "S1_R1.fastq.gz"
    bytes_1: 1201431
    sha256_1: "..."
    fastq2: "S1_R2.fastq.gz"
    bytes_2: 1723469
    sha256_2: "..."
```

- **The commit pins the rest.** It fixes `IMAGE`, `lock.yaml` and the pipeline
  definition, so the Nextflow command line rebuilds from them and isn't stored. The
  parameters are stored: an exact re-run passes the pipeline section as recorded, as its
  params file, without building it from `pipeline.sh` again. `pipeline.sh` at the same
  commit still gives the Nextflow command and the steps, which skip measuring what the
  record holds, and the job's own copy of `job.yaml` is the record.
- **The databases it read.** The job writes each one's entry: the lock's, for one the
  commit pins, or else its file count and bytes, which an exact re-run then checks, since
  nothing else pins a site's own database.
- **No site paths.** `db:` names resolve against `core.db_dir`, and `code:` names against
  the code directory. Hosts, the Wrike task ID, timings, the host's Apptainer version and
  the CPU model stay in `run_state.json`.
- **Written twice.** `run` writes a first record, from the parameters `pipeline.sh`
  gives before anything is measured, so a run that fails early still has one. The job
  rewrites it once the parameters are final, and again at the end of Compute, when it
  also copies it, and `job.yaml` with its samplesheet reduced to the file's name, into
  `results/`. A run under `--dev`, from the install directory's own files, has
  `dev: true` and an empty `commit`.
- **Inputs are found by checksum.** `--inputs=<dir>` names where a re-run looks for
  its FASTQs, subfolders included, and each file is matched to the record by its SHA-256,
  so names and paths can differ from the original run. To keep `run` fast on the login
  node, it shortlists files by size, which the record also holds. The job then checks each
  SHA-256 while staging, and fails on a mismatch or a missing file.
- **Input checksums** are taken from the files as given, on the compute node during
  staging, so `run` stays fast on the login node.
- **Measured values are recorded.** Detected primers and the sequencing platform land in
  the pipeline section. Each input's batch, which ampliseq uses to train DADA2's error
  model, lands in its `run` field. A re-run skips detection and keeps the original batches,
  whatever the files' paths.
- **Output checksums are recorded.** At the end of compute, the job writes the
  SHA-256 of every file in `stable-files` to `outputs`, read as that file says. They're
  taken from a copy of the tables pruned and scrubbed as Present will publish them, since
  a prune list can delete a core table or drop its empty rows. A re-run
  at any site compares its own core tables against them. A record published in
  `results/` has the run's tables beside it, so `run` copies each one whose checksum
  is the record's into the run directory, and where a table differs, the job compares
  the two number by number, as "What same output means" describes. A record copied
  elsewhere alone gets the checksums compared. The run's notes, and `status <uid>`,
  say how every table compared, and the state and history keep the comparison.

**Two kinds of repeat:**

| You want | Command | What's reused | What's checked |
| --- | --- | --- | --- |
| The same run again | `gnoto run record.yaml --inputs=<dir>` | Commit, inputs, parameters | Inputs and databases match their checksums, and outputs are compared with the record's at the end |
| The same recipe on new samples | `cp job.yaml new.yaml`, edit its samplesheet, then `gnoto run new.yaml` | Pinned version and answers | The new samples lint like any other job, and primers are measured again |

A Wrike request whose `[pipeline]` answer is `repeat`, with `[--previous_run]` naming an
earlier run's uid or address, does the second: it reads that run's `job.yaml` from
`history/<uid>/`, so it works after the results expire, and swaps in the new samplesheet.
The job then runs at that run's version: when that isn't the version `gnoto wrike` runs, its
scan hands that one task to it, as `gnoto wrike <task_id>`, one such task each scan, and the
listener leaves the task to the scan. A version from before requests read their answers by
the options in their questions' brackets can't take one, so such a request is turned down,
saying to repeat the run from the command line. The request's own `[--retention]`, when
answered, replaces the earlier run's, and once the job is submitted, the task's Pipeline
names the pipeline it runs, as every request's does.

**`lock.yaml`** pins what a pipeline's commit runs with, and `pipelines/lock.sh` writes
what it can: `containers.config`, and `databases` from the manifests in `core.db_dir`. Each
image's tag sits in a comment beside its digest, for reading. A pipeline gnoto writes itself,
such as biobakery, has no `upstream` or `containers.config`, because its modules name their
images by digest.

```yaml
schema: 1
upstream:
  repository: "nf-core/ampliseq"
  commit: "b9bd579c0480ee23ecf24655f51c0c67777cd6b3" # 3.1.0
nextflow_containers: "containers.config"
step_images:
  vsearch: "quay.io/biocontainers/vsearch@sha256:..." # 2.32.0--hd2be7a0_0
  rbiom: "ghcr.io/cmmr/gnoto-rbiom@sha256:..." # 008bf3987dab, from images/gnoto-rbiom
process_images:
  DADA2_TAXONOMY: "ghcr.io/cmmr/gnoto-dada2@sha256:..." # <tag>, from images/gnoto-dada2
databases:
  db:pplace/v1:
    files: 2
    bytes: 87272859
    tree_sha256: "..."
```

Every version gnoto chooses starts at the most recent stable release: the upstream pipelines,
Nextflow, tool images and nixpkgs. An older one is pinned only when the latest can't work,
with a comment beside it saying why.

`containers.config` is generated and passed with `-c`. It gives every Nextflow
process a digest, including those in the nf-core pipelines, without editing their
code. CI on `main` fails if any address still uses a tag, so this is caught before a
release is tagged.

`pipelines/lock.sh containers <pipeline>` builds it by reading every module in the pinned
pipeline for its Docker-style address, the one a module uses for engines other than
Singularity, and every alias a process is included under. It asks the registry for each
address's digest, the SHA-256 of the manifest it serves for the tag, which for a
multi-platform image is the index and must list `linux/amd64`. It then writes a `withName`
selector for each process name and alias, which beats the module's own `container`. An
address with no registry takes the pipeline's own `apptainer.registry`. The `https://` image
files that nf-core names for Singularity and Apptainer are passed over, because a downloaded
file generally has no registry digest. Reading every module, rather than running `nextflow
inspect`, also covers processes that only a hand-added parameter turns on.

A process `lock.yaml` names under `process_images` gets that image instead, one gnoto builds,
by digest. Its line's comment still names its module's address, so `check` can still tell
whether the config matches the modules at the pinned commit, and `check` fails when the config
and `process_images` disagree. ampliseq's `DADA2_TAXONOMY` runs in `gnoto-dada2` this way.

One kind of image is the exception. Seqera's pixi-built images, whose entrypoint is
`/shell-hook.sh`, put their tools on `PATH` only there, and `apptainer exec` never runs an
entrypoint, so their tools can't be found. A process whose image is one of those takes its
module's own `https://` file for Apptainer, which Seqera's registry serves at
`.../blobs/sha256/<xx>/<digest>/data`, a path naming the file's SHA-256. `lock.sh` downloads
each one to check it, and accepts no other kind of `https://` file. ampliseq has 5 such images,
in 14 selectors, and taxprofiler none.

`.github/workflows/checks.yml` runs `pipelines/lock.sh check` on every push, in the image
`IMAGE` names. It fails on any image a job can run that isn't named by a digest its registry
has, in `IMAGE`, a Dockerfile's `FROM`, the step images, `containers.config` or gnoto's own
modules, and on a `containers.config` that no longer matches the modules at its pinned
commit.

**File formats.** Every structured file gnoto writes is YAML except `run_state.json` and
`progress.json`.
Scripts rewrite those throughout a run, `jq` already manages them, and the progress
page fetches `progress.json` in the browser.

**What's published.** `run_state.json` is never published, because it holds hosts and
the Wrike task ID. The progress page reads `progress.json`, which carries only what the
page shows. `record.yaml` is published, and so is a copy of `job.yaml` with the
samplesheet reduced to its file name. The pages load no third-party scripts or fonts:
`present/` ships a Tailwind CSS file built once and the fonts, so local results display
offline too. The pipelines' own reports may still load a little from the network: fastp's
loads Plotly from its CDN, and MultiQC's and Nextflow's reports a favicon and an image.

Present takes this site's paths out of every text file in `results/`. The run directory
becomes `./`, the database directory `db:`, the code `gnoto:`, the rest of the data
directory `data:`, and `$HOME` `~`. It warns about any file that still names one, and a
binary file that can't be rewritten should be pruned.

**The progress page.** `present/progress.sh --watch <pid>` renders `results/index.html` and
`progress.json` every 10 seconds, and checks for the cancel file every 2, sending the job
SIGTERM once. `-ansi-log false` prints no task completions, so it reads each Nextflow run's
processes from the `-log` file beside the step's console output. The page carries its own
state, so it also reads from disk. Present replaces it with the dashboard, and the followup
renders it once more for a run that didn't complete. With S3, the page and `progress.json`
are uploaded to the run's address whenever they change, from submission, which renders the
page once on the login node, until Present replaces it there too. Pages are uploaded with
`Cache-Control: no-cache`, so CloudFront never serves a stale one.

## Versions and the code cache

Every job runs from a read-only copy of its commit in a cache on shared storage. A
job can run for days on compute nodes, and later jobs on the same commit can reuse
the copy. This includes jobs on the current release, so editing the install
directory can't silently change a run.

| You write | It means |
| --- | --- |
| `ampliseq` | The current release, named in `<data_dir>/current` |
| `ampliseq@1.2.0` | The commit tagged `v1.2.0` |
| `ampliseq@<40-character commit>` | That commit, with a lint warning if no tag or `main` reaches it, because GitHub serves such commits today but doesn't promise to |
| `ampliseq@main` | That branch's current commit, with a lint warning because it moves |

Whatever is written gets resolved once, and the record holds the commit. Only full
commit IDs work, because a short one can be ambiguous, and a fetch can't expand one. A
release and a branch are looked up with `git ls-remote` on the repository, which the code
records: a release's `VERSION`, a clone's `origin`, or `https://github.com/cmmr/gnoto`. A
repository on the same machine is a `file://` address, as the test bed's is.

**Fetching uses git, from the image,** because git checks the content against the
commit hash and a downloaded archive gets no such check.

```bash
git -C "$DATA_DIR/repo.git" fetch --no-tags "$REPOSITORY" "+$COMMIT:refs/gnoto/$COMMIT"
TMP=$(mktemp -d "$DATA_DIR/versions/.tmp.XXXXXX")
chmod 2775 "$TMP"
git -C "$DATA_DIR/repo.git" archive "$COMMIT" | tar -x -C "$TMP"
printf 'commit: "%s"\nrepository: "%s"\n' "$COMMIT" "$REPOSITORY" > "$TMP/VERSION"
find "$TMP" -type f -exec chmod a-w {} +
mv "$TMP" "$DATA_DIR/versions/$COMMIT"
```

This runs under `flock` and lands by rename, so two jobs starting together can't
collide. The temporary directory sits inside `versions/`, so the `mv` is an atomic rename
on one filesystem. `$REPOSITORY` is the record's `repository`, so a record from a fork
fetches from that fork. The fetch takes the commit's whole history, which for gnoto is a few
megabytes, so `upgrade` can list the commits between two versions and `lint` can tell
whether `main` or a release reaches a commit. The ref under `refs/gnoto/` keeps the
objects from git's garbage collection. The files land read-only, but the directories stay
group-writable, so any group member can delete a version: removing a read-only file needs
write permission only on its directory. `VERSION` tells the copy its own commit and
repository. It happens on the login node before submission, along with pulling that
version's image. The job then runs with that version's own launcher, helper and image.

**Handing a command over.** A command that calls for another version, such as a job file
naming `ampliseq@<commit>`, fetches it, leaves a hand-over naming the commit in the
launcher's private directory, and exits. The launcher then runs that version's own
launcher with the same arguments, setting `GNOTO_INSTALL_DIR`, so it reads the install's
`config.yaml`, and `GNOTO_RESOLVED`, the commit, so a moving name such as `main` isn't
resolved a second time. Two image starts are the cost. A Slurm job's `--wrap` sets
`GNOTO_INSTALL_DIR` and names the launcher of the version that submitted it, so a job and
its followup keep their version whatever becomes current. `gnoto upgrade` hands over to the
new version's `lint` the same way.

**`--dev`.** `gnoto new`, `lint`, `run` and `start` take `--dev`, and `gnoto exec --dev`,
which run the install directory's own files as they stand, in its own image, for
development. The install directory's launcher acts on it. The record has `dev: true` and
no commit, and `run record.yaml` and `resume` refuse it. A `--dev` job runs from the
install directory, so replacing that directory under it breaks it, as it did before the
version cache.

**Compute nodes have network access.** Jobs download the nf-core pipelines, Nextflow
plugins and tool images from the compute node they run on, and database fetches run there
as Slurm jobs. Nextflow keeps one clone per pipeline commit in `NXF_ASSETS`, so jobs on
different commits of one pipeline can run at once. That needs Nextflow 26.04 or later, with
`NXF_SCM_LEGACY` unset. A download or pull that a step depends on fails with a message
naming what it couldn't reach, and stops the job with that command's error, rather than
leaving a later step to fail on a missing file. Wrike updates are the exception, as the
command line section describes.

**Pruning.** `versions/` and `images/` only grow. `gnoto prune` removes the versions and
images that no running or waiting job uses, keeping the current release's, and any version
used in the last hour, which covers a command being handed from one launcher to the next.
It shows the plan and asks before deleting, unless given `--yes`. A version is renamed
before it's deleted, so a half-deleted one never looks whole. Anything it removes is
fetched again by commit or digest when a job needs it, so job files kept elsewhere don't
have to be found first. An image file stays while a version it keeps names it, by the file
name each puller gives it: the launcher's `gnoto-<digest>.sif`, a step's
`<address>@sha256-<digest>.sif`, and Nextflow's `<address>@sha256-<digest>.img`. So does
anything pulled in the last hour, and a local `.sif` an `IMAGE` or `lock.yaml` names, which
can't be pulled again, as an image under test can be. A version from before the lock files
named its task images by tag, so they go, and are pulled again if it runs.

```text
<data_dir>/
  current              commit of the current release, then its repository, a line each
  repo.git/            bare fetch cache, made with --shared=group
  versions/<commit>/   read-only code, with a VERSION naming its commit and repository
  versions/.lock       the cache lock, held shared by starting jobs and exclusively by prune
  runs/<uid>/          run directories
  history/<uid>/       job.yaml, record, final state and any error summary, kept after results
                       go, when the state gains removed_utc, and the run's lock once its run
                       directory has gone
  expiry/<uid>         removal time of results still waiting to expire
  nextflow/            NXF_HOME and NXF_ASSETS
  images/              shared .sif files
  logs/                service logs and heartbeats, rotated by the daily timer
  generated.yaml       written by config, same mode as config.yaml
```

**Image files.** `images/` holds only finished `.sif` files, shared by every user:
Nextflow's `apptainer.cacheDir`, the gnoto image the launcher pulls, and the step images.
Each is pulled to a temporary name and renamed. Apptainer's own layer cache
[can't be shared between users](https://apptainer.org/docs/user/main/build_env.html), so
`APPTAINER_CACHEDIR` points at a per-user directory on node-local storage, which also
keeps layers out of home directories.

**Compatibility:**

- **There's a floor.** gnoto refuses any commit older than the first release. Each commit
  from phase 4 on has a one-line `COMPAT` file, 1 to start with, and a version runs only
  commits whose `COMPAT` is at least its own, which it reads from the commit before
  extracting it. A commit without one predates the version cache and can't take a
  hand-over. Until the first release, the floor is phase 4's commit, and a change that
  breaks how versions hand over or read shared state raises the number. The first release
  raises it once more, and then it never moves.
- **Settings are only added.** An old version reads today's `config.yaml`, so a
  setting is never renamed or given a new meaning. Versions also run against a config
  older or newer than themselves, so each one ignores keys it doesn't know and treats a
  missing key as its default. A version that needs a Wrike field `generated.yaml` doesn't
  hold skips only that one side effect. Only the current release checks `config.yaml`
  for unknown keys.
- **Shared state is only added to, as well.** The current release's `status`, `expire`
  and `remove` act on runs that older versions made, and an older version reads today's
  `generated.yaml`. So `run_state.json`, the `history/` and `expiry/` layouts,
  `generated.yaml`, `current`, the hand-over and what one launcher passes another,
  `GNOTO_INSTALL_DIR` and `GNOTO_RESOLVED`, follow the same rule. The install directory's
  launcher is never upgraded, so it stays small. `run_state.json` carries a `schema` field.
- **Jobs start with `sbatch --wrap`.** Slurm runs a copy of a batch script from its
  spool directory, so `$0` can't locate the code.

## Configuring integrations

`gnoto config` does all the one-time configuration but Wrike's space, workflow, folder and
request form, which a person sets up first, since
[Wrike's API can read and submit forms but not create them](https://developers.wrike.com/llms.txt),
and makes workflows and often spaces only for an account admin.

Every step is safe to repeat. It looks for each object it makes by name and adopts it if
it exists. Otherwise it shows the plan, asks before creating the object, and records its
ID in `generated.yaml`. `--dry-run` stops after the plan.

Each step is `gnoto config <name>`. S3 and SQS share the `aws` section and each has its own
step, and systemd has no section. An integration whose section is off or missing is skipped:

| Integration | `config` does | Done by hand |
| --- | --- | --- |
| Core | Asks for the data and database directories and how long runs are kept, creates the directories, generates `RUN_ID_SALT` | Install Apptainer if missing. Off `PATH`, run `gnoto init --apptainer=<path>` first |
| Slurm | Asks where Slurm's commands and `slurm.conf` are, then for the partition, account, largest task and run time limit, suggesting what `sinfo` reports. `--on` takes every suggestion | Load Slurm's module first, so its commands are suggested |
| Apptainer | Asks where Apptainer is and for the paths containers must see | None |
| S3 | Asks the deploy profile, region, bucket, domain and certificate, offering the account's own, writes them, and offers to deploy: gnoto's IAM user, whose key it writes to `config.yaml`, the bucket or an existing one's policy, CloudFront and its function, and with a Route 53 hosted zone, a domain's DNS records and, unless one's issued, its certificate. Then checks it all with gnoto's keys | An AWS CLI profile that can create the stacks, or an access key to make one from. A domain outside Route 53 needs its own certificate and DNS. A site that sets up its own bucket and CloudFront fills in `aws.s3.results_base_url` and gnoto's keys |
| SQS | Asks the deploy profile and region, and offers to deploy the SQS stack: queue, Lambda and API Gateway for the Wrike webhook, with Globus's app set the Lambda and API Gateway for Get the data, and the queue policy for gnoto's IAM user | The same profile. A site that sets up its own queue fills in `aws.sqs.queue_url`, `webhook_url` and `access_url` |
| Wrike | Takes up what a person set up, from `wrike.folder`: the space, and from the folder's test request the workflow and form. Creates its three custom fields, tests that the bot can work in the folder, and makes the webhook when SQS is set up. Shows what it read from the test request, and moves that to Cancelled | Needs a Business plan or above. Create the bot account and its token. Set up the space, with the bot its admin, the workflow, the folder and the request form, and submit a test request, as [Setting up Wrike](https://cmmr.github.io/gnoto/wrike/) says |
| systemd | Fills in the unit templates, installs them as user units, enables them and turns on linger | Run it from the service account's own login session. Ask an admin if linger is refused |
| Globus | With the client credentials in `config.yaml`, creates the run folder, checks that no permission opens it to everyone, and checks once, with a test folder shared with the client and unshared again, that the client can share a run. Says how to register the dashboards' app, and to run `config sqs --deploy` once it's set | Create the guest collection and a client for gnoto, give the client the Access Manager role on the collection, register the dashboards' app, a public client returning to `<results_base_url>/access.html`, and put the collection's UUID and URL and both clients' IDs, and gnoto's secret, in `config.yaml` |

**Wrike.** A person sets Wrike up first, with their own account, as the docs site's
[Setting up Wrike](https://cmmr.github.io/gnoto/wrike/) says, since a bot shouldn't be an
account admin: a space, with the bot as its space admin; a workflow with gnoto's six
statuses; a folder for gnoto's tasks; a request form; and a test request made with the
form. `config wrike` then needs only the folder.

- **What a bot can do:** `config` names the bot's user type, such as Regular User, from its
  `userTypeId` and `GET /user_types`, and its admin flag from `GET /contacts?me=true`. On
  CMMR's account (2026-11-17), such a bot, as the gnoto space's admin, could set the space's
  default task workflow and make folders and custom fields, and was refused (403,
  `not_allowed`) adding or renaming a workflow's status. Wrike's API has no call that makes
  a space's own workflow, and makes account workflows and, on CMMR's account, spaces only
  for an admin. It can't make a request form at all.
- **Any folder, any space:** gnoto needs a folder where the bot can create and change tasks,
  comment and attach files, in a space where it can use the workflow and its three custom
  fields, and the form saves to the folder. A space of gnoto's own is the tidy choice, since
  a space's custom fields show on every task in it, but any space will do. `config` leaves
  the space's default workflow alone: gnoto sets each task's status itself, and the form
  sets its requests'.
- **The folder:** `wrike.folder`, by its name or its Wrike link, whose number `GET /ids`
  (`type=ApiV2Folder`) turns into its ID. `config` suggests the newest folder the bot can
  see, since only a folder read by its ID says when it was made, and a name in more than
  one space asks for the link. The space is the one whose folders include it.
- **The test request:** the folder's newest task whose description names an option in
  brackets. The workflow is the one its status is in, a space's own workflows listing only
  under `GET /spaces/<id>/workflows`, apart from the account's. Wrike's API doesn't say
  which form made a task, so the form is the one, of the space's and the account's, with
  the most of the questions its description answers. A request still Submitted that gnoto
  hasn't run is the test request: `config` shows what it read from it, says so in a comment
  on it, and moves it to Cancelled, so it never runs. One that moved on only shows the
  workflow and form, as on a later run of `config`. With no request, the workflow is the one
  with gnoto's six statuses, the space's own first, and there's no form.
- **Custom fields:** [`POST /customfields`](https://developers.wrike.com/reference/postcustomfieldsempty.md)
  creates three in the space, the columns of the folder's table, all filled by gnoto:
  Pipeline, whose answers are the pipelines, with `allowOtherValues` turned off, since it
  defaults to on for dropdowns, and `config` changes its answers to match; Results, the
  run's address; and Expiration, the date that holds each run's removal time, the one
  thing people change once a run has started. A request's Pipeline is set when its job is
  submitted. Lookups stay inside the space, because an account can hold many fields that
  share a title. The bot makes them as the space's admin, which `config` checks first, from
  `GET /spaces/<id>?fields=["members"]`.
- **The write test:** `config` creates a task in the folder with gnoto's Running status and
  the three fields, comments on it, attaches a file, then deletes it, so a bot that can't
  do what gnoto does there is caught now, not on a job.
- **Answers in the description:** a request's answers arrive in its task's description,
  where Wrike puts every answer the form maps nowhere else, as the question's title in
  bold, each answer on a line of its own below, and a blank line between, in the form's
  order. A question shown and left blank is its title alone, and one the form hid isn't
  there, as in
  `<b>Taxonomy reference [--ampliseq.dada_ref_taxonomy]</b><br /><br /><b>Taxa to exclude [--ampliseq.exclude_taxa]</b><br />mitochondria<br />chloroplast<br /><br />`,
  from the first gnoto request on CMMR's Wrike (2026-11-17). A question gnoto reads names
  the `gnoto start` option it answers in square brackets in its title, such as
  `[--hostremoval_reference]` or `[--ampliseq.picrust]`, and `[pipeline]`, whose options
  start with a pipeline's name or `repeat`, and `[--previous_run]` for a repeat.
  `wrike_task_answers` splits the description on the bold titles, then strips tags and
  decodes entities, so an answer's own text can't pose as a question, and keys each answer
  by the brackets, joining several with commas. It reads answers on one line or in a list
  too. A question without brackets is left alone, so a form's wording is its owner's.
  `gnoto wrike` checks each answer against the option's labels, so a description edited by
  hand can't ask for more than gnoto takes, and an option the form doesn't ask, or a
  question left blank, takes its default. A request with no `[pipeline]` falls back to the
  Pipeline field, and with neither, is turned down.
- **Request form:** built however its owner likes, as the guide says, which gives an
  example: Pipeline first, a Settings question gating each pipeline's less common options
  behind Custom, the questions people must answer, such as host removal, then Title,
  retention and the samplesheet, each piece of text in its own block to copy. `config` and
  `lint` read the form found from the test request, through the
  [read endpoints](https://developers.wrike.com/llms.txt), for a key `gnoto start` doesn't
  take, a question type that doesn't fit the option, or an answer gnoto doesn't know.
  Those endpoints don't say where a question's answer goes, or which option a follow-up
  question belongs to, so neither is read: `GET /request_forms/<id>` lists every question
  on its page, follow-ups among them, flat, each with only its title, type, helper text,
  whether it's required, and its options, and a follow-up asked under several options once
  for each.
- **Webhook:** it subscribes to `TaskCreated` for new requests, `TaskDeleted`, and
  `TaskCustomFieldChanged` for edits to the Expiration date. Webhooks can't be edited, so
  `config` compares the events and replaces the webhook if they differ, deleting the old one
  first to avoid double delivery.
- **Statuses:** a person makes these in the workflow, named exactly so.

  | Status | Wrike group | Set by |
  | --- | --- | --- |
  | `Submitted` | Active | The request form |
  | `Running` | Active | `gnoto wrike` once the job is submitted, or `run`, which creates CLI tasks in this status |
  | `Completed` | Completed | The followup, on success |
  | `Failed` | Cancelled | The followup, on failure, including a failed publish or a run Slurm lost. Also `gnoto wrike` on a rejected request, and `run` when a CLI job's submission fails |
  | `Cancelled` | Cancelled | The followup, after a cancel |
  | `Expired` | Completed | The teardown |

**S3 and SQS.** Each is its own CloudFormation stack, so a site can set up either one
alone, and its own subsection of `aws` in `config.yaml`, with its own `enabled`. Each stack
is one file that's safe to re-deploy and removable in one command, with no new tool to
install. S3 publishes results, and SQS delivers Wrike's webhook and the dashboards'
requests for Globus access to the listener.

- **One command each.** `gnoto config s3`, from a terminal, asks everything S3 needs,
  offering what the account already has:
  1. **The profile to deploy with:** the only AWS CLI profile in `~/.aws`, or the one
     chosen from several. With none, it asks for an access key, to save as the profile
     `gnoto` in the person's own `~/.aws/credentials`, which only they can read, never
     in `config.yaml`, which gnoto's group reads. It checks the profile works, saying who
     it signs in as.
  2. **The region,** suggesting the profile's own.
  3. **The bucket:** one of the account's, unless it has a bucket policy of its own,
     which the stack's would replace, or a new one, named for the account unless given.
     A name another account has is turned down.
  4. **Where the dashboards are served:** CloudFront's own address; a name in one of the
     account's public Route 53 zones, `gnoto.<zone>` unless given; or a domain elsewhere.
     For a name in a zone, it offers the issued certificates in ACM in us-east-1 that
     cover it, or making a new one, and with none issued, asks nothing and the deploy
     makes one. A domain elsewhere needs an issued certificate.

  `gnoto config sqs` asks only the profile and the region, and shows whether Get the data
  is on. `--deploy` asks none of it, and takes what `config.yaml` holds. Either lists every
  setting it's about to apply, one to a line, then the stacks it creates or updates, and
  asks to go ahead, yes by default; only then does it write the profile and `config.yaml`,
  the `aws` section's included, and deploy. `--yes` answers for a script, and `--dry-run`
  stops after the list. `--on` and `--off` write what `--deploy` needs filled in, and
  deploy nothing.
- **Two ways to set up.** A site that runs its own bucket and CloudFront, or its own
  queue, fills in `aws.s3.results_base_url`, or `aws.sqs.queue_url`, `webhook_url` and
  `access_url`, and its own keys, and `lint` checks them. `service/aws/` ships what such a
  site attaches itself: the CloudFront function that serves directory pages, the Lambda
  that checks Wrike's signature, the Lambda behind Get the data, and the IAM policies
  gnoto's keys need.
- **Two sets of credentials:** the deploy profile, `aws.deploy_profile`, creates the stacks
  and gnoto's IAM user, and is used for nothing else. Everything else uses gnoto's
  least-privilege IAM user, whose access key a deploy writes into `config.yaml` when it
  makes one: when `config.yaml` holds none of the user's keys, as long as the user has
  fewer than two.
- **One IAM user:** a small third stack, `gnoto-iam`, holds it, deployed by whichever of
  the S3 and SQS deploys runs first. The S3 and SQS stacks each attach their own policy to
  it, so its keys cover whichever of the two is set up. Removing a stack removes its
  permissions.
- **Stack outputs,** such as the CloudFront address and the queue, webhook and access URLs,
  go to `generated.yaml`. A value in `config.yaml` overrides them.
- **Permissions:** the policies include `sqs:GetQueueAttributes`, which the daily `lint`
  uses to count waiting messages.
- **Results URL:** `aws.s3.results_base_url` is the address that serves the run prefix, so
  runs sit at the domain's root, as `https://results.example.org/<uid>-<token>/`, while
  their objects stay under `<run_prefix>/` in the bucket, where the IAM user may write. The
  bucket's name never shows, so it needn't be a domain.
- **The stacks** are `gnoto-iam`, `gnoto-s3`, `gnoto-sqs` and `gnoto-certificate`, from
  `service/aws/stacks/`, with the CloudFront function and the Lambdas filled in from their
  files at deploy, the Lambdas without their comments, since CloudFormation takes inline
  code only up to 4,096 characters. A bucket the S3 stack makes is private, read by
  CloudFront through an origin access control, and kept when it leaves the stack or the
  stack goes; an existing bucket gets the same policy. The IAM user may write only under
  the run prefix. The distribution serves the run prefix at its root, through its origin
  path `/<run_prefix>`. CloudFront caches an object for at most five minutes unless it says
  otherwise, so removed results soon leave its edge. With a hosted zone, the stack makes
  the domain's A and AAAA alias records; for a domain elsewhere, `config` says where to
  point its DNS. A certificate gnoto makes is in the stack `gnoto-certificate`, deployed in
  us-east-1, the only region CloudFront takes certificates from, whatever `aws.region` is,
  and validated through the zone. The SQS stack's queue keeps a message 14 days and hides
  one being handled for 10 minutes, and Wrike posts to an HTTP API's `POST /wrike` route in
  front of the Lambda, which runs `python3.14`: Lambda's `python3.15` is a public preview,
  which AWS says isn't for production. With `globus.app_client_id` and S3 set, the stack
  adds Get the data's Lambda behind a second HTTP API's `POST /access`, which allows only
  the results' origin, and whose Lambda may read only each run's `globus.json`.

**systemd.** Unit templates are filled from `slurm.bin_dir` and `slurm.conf`,
because a user unit doesn't read the login shell. The listener installs when SQS is
configured with Wrike, Globus or both. The polling timer for `gnoto wrike` installs whenever
Wrike is configured, unless `wrike.poll_minutes` is 0. The daily timer,
`gnoto-daily.timer`, installs either way, so a CLI-only install gets expiry with no daemon.
It runs the expiry check, `lint` for the health file, Wrike replays, delayed deletions and
log rotation. Every unit runs as the service account, which also owns form jobs. The units
are `gnoto-daily.timer`, `gnoto-wrike.timer` and `gnoto-listener.service`, from
`service/systemd/`, and run the install directory's launcher, so they always reach the
current version: `gnoto _daily`, `gnoto _poll`, the scan, and `gnoto _listen`. Each writes
a heartbeat and a log in `<data_dir>/logs/`. `gnoto upgrade` restarts the listener, which
runs for good, or says how. Its settings, and the paths its container sees, are those it
started with, so it also stops when `config.yaml` or `generated.yaml` changes, and systemd
starts it again with the new ones, within about 30 seconds. Without Slurm, the listener stops after starting a job, so the
launcher can start it, and systemd starts the listener again.

Units and linger belong to one host, so `generated.yaml` records which one. `config
systemd` refuses to install on another host unless given `--move`, and `status` shows the
host. Each unit checks that `generated.yaml` names its own host before doing anything, so
after a move the old host's units do nothing. The account the units run as, usually a
service account, runs `config systemd` from its own login session, because
`systemctl --user` needs that account's session bus, which `sudo -u` doesn't provide.

**Globus.** Every Globus call uses the client credentials in `config.yaml`,
`globus.cli_client_id` and `cli_client_secret`, passed only to the call that needs them.
Any group member's command can then authenticate, and nobody runs `globus login`, whose
token would sit in one person's home directory. Creating the guest collection stays
manual, since it depends on the site's endpoint and its policies.

A run's zip goes to `<globus.dir>/<run_prefix>/<uid>/`, and Publish grants nobody
anything. Globus lets anyone list the folders above one shared with everyone, so any
anonymous or all-users permission on a run would let anyone signed in to Globus list every
run and download any, as Daniel found (2026-11-12). Instead, whoever has a run's dashboard
address may have its data through their own Globus sign-in, with no list of who that is:

1. **Get the data,** on the Overview in place of Download everything, signs the reader in
   to Globus with PKCE, through the dashboards' app, `globus.app_client_id`, a public
   client. The PKCE verifier stays in the tab's session storage.
2. **The return page,** `<results_base_url>/access.html`, `<run_prefix>/access.html` in
   the bucket, one page for every run since Globus returns only to an address the app was
   registered with, checks the sign-in's state and posts the code, the verifier and the
   run's folder to Get the data's Lambda.
3. **The Lambda** refuses an address without the `globus.json` Publish writes beside a
   Globus run's dashboard, exchanges the code, asks Globus Auth who signed in, revokes the
   token, and queues only the identity.
4. **The listener** checks the run against its state, its token included, grants the
   identity read on the run's folder with gnoto's client, which holds the Access Manager
   role on the collection, and answers at `<run's folder>/access/<request>.json`. The
   dashboard waits for that answer, and then its button downloads the zip, with a link to
   transfer it in Globus's web app instead.

A run is shared with at most `globus.max_people`, 20, identities, since a collection holds
at most 1000 permissions. The permissions are the record of who has access, and the
teardown deletes every one on the run's folder, so the run's state, which another account
may own, holds none of it. Someone already granted can take the `?download` link under
the button, which asks Globus to sign them in.

**A run's address.** A run's dashboard is at
`<results_base_url>/<uid>-<token>/`, where the token is 80 random bits, made
with the run's state. The uid alone shows wherever the run does, in `squeue`, `status`,
the zip's name and Wrike, so it can't keep the address secret, and the token can: with a
thousand runs live, guessing one would take about 10^21 requests. The address is what
gives access, as it is for a zip on S3, and nothing limits how fast it can be guessed.

## Images

We host the images we build, plus one vendor-built image, on GitHub Container
Registry (GHCR). Everything else is pinned by digest where it already lives.

| Image | Comes from | Host on GHCR? | Why |
| --- | --- | --- | --- |
| `gnoto`: the tools listed under "Host and image" | Built with Nix | **Yes** | Every script and Nextflow run on it |
| `gnoto-rbiom`: R, rbiom, h5lite | Built with Docker from rocker's R image, with pak installing a lockfile resolved against Posit's dated CRAN snapshot | **Yes** | Nobody else can provide it |
| `gnoto-kneaddata`: KneadData from its `master` branch | Built with Docker from KneadData 0.12.4's BioContainers image, with `master`'s `kneaddata` package in place of the release's | **Yes** | No release has the fix for its parallel TRF yet |
| `gnoto-dada2`: DADA2 1.38.0 whose classifier repeats under `set.seed()` | Built with Docker from the image ampliseq's DADA2 modules name, with DADA2 rebuilt from a commit on `cmmr/dada2` | **Yes** | No DADA2 release breaks its classifier's ties reproducibly |
| `bowtie2_htslib_samtools_pigz` | `community.wave.seqera.io` | **Yes, a mirror** | It's one vendor's registry, with no formal retention policy that we could find |
| KneadData's base, MetaPhlAn, HUMAnN, mOTUs, Nonpareil, Marker-MAGu, EsViritu, MultiQC, biom-format, vsearch, gotree, minimap2, sra-tools | `quay.io/biocontainers` | No | Pinned by digest, and archived on Zenodo by any release that changes them |
| The images ampliseq and taxprofiler use | Wherever upstream names them | No | Pinned through `containers.config`, and archived the same way |

**Publishing.** `.github/workflows/images.yml` runs `images/publish.sh` whenever a push to
`main` changes a recipe, `IMAGE` or the workflow. It builds gnoto with Nix and `gnoto-rbiom`,
`gnoto-kneaddata` and `gnoto-dada2` with Docker, copies each image `images/mirrors.txt`
lists, by tag and digest, with its digest kept, and pushes them to `ghcr.io/cmmr/`. An image gnoto builds is
tagged with the first 12 characters of its recipe's git hash, so a recipe already published
is left alone, and a copy keeps its source's tag. The run lists each digest, which `IMAGE`,
`lock.yaml` and the modules then name in a commit of their own, since an image has to exist
before a commit can pin it. Every recipe carries the `org.opencontainers.image.source` label,
which links a package to this repo.

To test a change to a recipe before it's published, `test/testbed/testbed.sh image
[gnoto|gnoto-rbiom]` builds a `.sif` into the test bed's `<data_dir>/images/` and names it in
`IMAGE` or `lock.yaml` as a bare `<name>.sif`, which is never pulled. CI's check refuses a
bare name, so it never reaches `main`.

**How GHCR works:**

- [Images belong to an account or organization](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry),
  as `ghcr.io/cmmr/<image>`, and can be linked to any repo. There's no per-repo switch.
- [Public packages are free](https://docs.github.com/en/billing/concepts/product-billing/github-packages).
  Container storage and bandwidth are "currently free", with at least a month's notice
  before any change.
- Public images can be pulled anonymously. A new package can start private, and
  organization owners control publishing under
  [Package Creation](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility).
  `cmmr`'s four were public from their first push.
- GitHub Actions publishes with `GITHUB_TOKEN`, which also links the package to that
  repo. The limits are 10 GB per layer and a 10-minute upload.

**Images are OCI, built in CI.** GitHub Actions runs Nix and pushes the result with
`skopeo`, so nobody needs Nix on the cluster. Docker and Podman users can run the same
images. Apptainer converts on pull and
[the local `.sif` differs each time](https://apptainer.org/docs/user/main/docker_and_oci.html),
which doesn't matter because identity is the registry digest.

**gnoto's digest follows from its recipe.** The Nix tarball rebuilds byte for byte, and
skopeo, run from its own image by digest, gzips each layer the same way every time, so the
same recipe gives the same registry digest wherever it's built: the test bed's build and
GitHub's runner gave the same one. `publish.sh` learns the digest from a local registry
before pushing, and fails when the tag on GHCR holds another, as a build that no longer
reproduces. Copying an image with `--preserve-digests`, as the mirrors are, keeps its
digest.

**`gnoto-rbiom` is built with Docker rather than Nix.** Its recipe,
`images/gnoto-rbiom/Dockerfile`, starts from rocker's build of the most recent R release, by
digest, and installs `pkg.lock` with pak. `lock.sh` makes that lockfile in the same base
image, against [Posit's CRAN snapshot](https://packagemanager.posit.co/) of one date, whose
Linux binaries install without compiling, so the build takes a minute. rbiom comes from its
GitHub commit until a release with the fixes gnoto needs is on CRAN or conda-forge. A rebuild
isn't the same image byte for byte, unlike the Nix ones, so its digest once published is its
identity. Nix's R packages trailed what rbiom needs: the pinned nixpkgs had ecodive 2.2.6,
and rbiom 4.0.0 needs 2.3.1.

**The `gnoto-rbiom` recipe stays in this repo,** so a recipe change lands in the same
commit as the script that depends on it. A general image for rbiom's own users would be
a separate product built from the `rbiom` repo, and the pipeline could adopt it by
changing one digest.

**`gnoto-kneaddata` is KneadData's latest release with `master`'s code.** KneadData 0.12.4's
parallel Tandem Repeats Finder splits a file's reads across `--threads` processes, and fails
when the last read lands just as one process's share is closed. That happens only for a file
of at most `threads * (threads - 1)` reads: 49 read counts of 1 to 240 at 16 CPUs, such as a
blank left with 4 reads, or a sample's 98 orphans. `master` has the fix, and no release does.
`images/gnoto-kneaddata/Dockerfile` starts from 0.12.4's BioContainers image, by digest, so
Python, Trimmomatic, TRF, Bowtie2 and FastQC are the release's. It replaces the `kneaddata`
package with the one in `master`'s tarball at a commit, checked by its SHA-256, and keeps the
release's Trimmomatic adapters, which `setup.py` downloads rather than the repository
holding. KneadData's three processes run in it. Once a release has the fix, they go back to
that release's BioContainers image and the recipe goes. Either way, KNEADDATA gives KneadData
at least 2 threads: with 1, KneadData sends its own progress into the file Tandem Repeats
Finder's results go to, overwriting their start, so each file's first repeat read is kept.

**`gnoto-dada2` is ampliseq's DADA2 image with DADA2 rebuilt from `cmmr/dada2`.** DADA2's
classifier, `assignTaxonomy`, breaks an exact tie between two reference taxa at random, with a
generator seeded from `std::random_device`, which `set.seed()` doesn't reach. So its bootstrap
confidences differ from run to run by a replicate or a few, and a taxon whose confidence is
near `minBoot` is named in one run and not the next. `cmmr/dada2`, a fork of DADA2's
repository, holds one change, which gives each sequence a generator seeded from R's, so its
ties break the same way at any thread count. Its branch `RELEASE_3_22-seeded-tie-breaks` is
Bioconductor's 1.38.0, the release ampliseq runs, with that change.
`images/gnoto-dada2/Dockerfile` starts from the image ampliseq's DADA2 modules name, by
digest, and rebuilds DADA2 in it from that branch's tarball at a commit, checked by its
SHA-256, with the image's own compilers, so R, Rcpp, RcppParallel and TBB are the image's. The
build checks that a tie repeats under `set.seed()` at 1 thread and at 4. Only
`DADA2_TAXONOMY` runs in it, named in ampliseq's `lock.yaml` under `process_images`. The change
is offered upstream as DADA2's pull request 2230, and once a DADA2 release that ampliseq runs
has it, the process goes back to ampliseq's image and the recipe goes.

**Archive.** A release that changes any image also gets an image bundle on Zenodo, in
case a registry changes. `nf-core pipelines download` can
[assemble the nf-core sets](https://nf-co.re/docs/nf-core-tools/cli/pipelines/download).
[Zenodo allows 50 GB and 100 files per record](https://support.zenodo.org/help/en-gb/1-upload-deposit/80-what-are-the-size-limitations-of-zenodo),
with a one-time increase to 200 GB.

## Databases

`lint job.yaml` finds missing databases and offers to fetch them. It evaluates the
pipeline definition with the job's answers and reads which databases the resulting
parameters name, so a job asking for human depletion needs `hostremoval/chm13v2phix/v1`
and nothing else from that family. `pipelines/databases.yaml` holds the command that
rebuilds each one, and the lock file holds its size.

```text
$ gnoto lint job.yaml
  OK    samplesheet: 24 paired samples, all readable
  FAIL  db:hostremoval/chm13v2phix/v1 is missing
  FAIL  db:metaphlan/mpa_vJun23_CHOCOPhlAnSGB_202403 is missing
Fetch 2 databases as Slurm jobs? They need <size>, and <free> is free. [y/N]
```

Fetches and builds run through the scheduler rather than on the login node, and
`--yes` accepts the prompt for unattended use. The form route always accepts it, and
submits the job with an `afterok` dependency on the fetch jobs.

**Fetching safely.** Each fetch writes into `<name>.tmp.<jobid>` under a lock for that
database, and renames it into place only on success. A marker, `<name>.fetching`, names
the fetch job, so a second `lint` reports "being fetched by job N" rather than starting
another fetch, and `run` submits with `--dependency=afterok:N`, and with
`--kill-on-invalid-dep=yes`, since a failed fetch would otherwise leave the job queued
for good. The followup then says which fetch failed. A marker whose job has gone is
removed. Without Slurm, the fetch runs on this machine like a job, and the job
waits for its marker to go before it starts work, then checks that the database arrived.

**Fetch and build scripts.** An entry's `setup` is a command that fills an empty
directory: the fetch job appends `<name>.tmp.<jobid>`, runs it in the image, moves the
`manifest.yaml` it writes to `<name>.manifest.yaml`, and only then renames the directory,
so the directory never appears without its manifest. On a failure it removes the
directory. An entry used as downloaded lists `files`, each with `url`, `md5`, `bytes` and
optionally `file`, the name to save it as, and its setup is `steps/fetch_files.sh <name>`.
Fixtures use the same script, as `fixtures/<name>/v1`, except those made from their
downloads, the shotgun fixtures cut short and `16s-v5v6`, which `steps/fetch_fixture.sh`
fetches, checks and makes, as [fixtures.md](fixtures.md) says. A samplesheet file in
`core.db_dir`, such as a fixture's, is one of the job's databases, so `lint` offers to
fetch a missing fixture as it does a database, and its lock pins it. A builder lists its
downloads under `sources`, with the same fields. Every download lands as `<file>.part`
and is renamed only once its size and md5 match. The shotgun pipelines' databases come as archives, which
`steps/fetch_shotgun_db.sh` fetches, checks and unpacks, and then checks for the files each
tool opens; `steps/build_host_reference.sh` builds the host references, in the images
taxprofiler's lock pins for its own index builds. An entry's `fetch_job` gives its fetch job's
CPUs, memory and time, which are otherwise 2, 8 GB and 24 hours.

**Identifying a database.** Parameters use logical `db:` names that resolve against
`core.db_dir`. Every name carries the database's version in its path, such as
`db:metaphlan/mpa_vJun23_CHOCOPhlAnSGB_202403` or `db:pplace/v1/bac16s.newick`, and a name
never changes content. A new build or upstream release gets a new path, so older versions
can still re-run, and a rebuild can't overwrite files a running job reads. Each fetch or
build script computes a SHA-256 over the sorted file tree once, and stores it in the
database's manifest, `<path>.manifest.yaml`, and the lock file. The tree digest is the
SHA-256 of `sha256sum`'s lines for every file, named relative to the directory and sorted
bytewise: `cd <dir> && find . -type f -printf '%P\0' | LC_ALL=C sort -z | xargs -0r
sha256sum -- | sha256sum`. A manifest holds `schema`, `path`, `files`, `bytes` and
`tree_sha256`, then what went in (each source's url, md5 and size), how (`built_with`, and
any tool's image, version and command), and `built_utc` and `built_by`.

**Checking downloads.** `pipelines/databases.yaml` records the md5 of every file a fetch
downloads, such as the human reference genome. The fetch checks each file against it before
any transformation, such as `bowtie2-build` or unpacking, and fails on a mismatch. A changed
upstream file is then caught before anything is built from it.

**Checking one.** Hashing hundreds of GB is slow, so `lint`, `run`, `start` and the job
compare a pinned database's file count and bytes with the lock, following links, and fail
on a mismatch. `gnoto lint --deep` and the job of an exact re-run from `record.yaml` compute
the full digest too. A `db:` name no lock pins, such as a site's own database, gets a
warning, and the record keeps its file count and bytes, which an exact re-run checks.

**Rebuilt references match.** A host reference is built from downloads the md5 check
confirms, in images pinned by digest, and `bowtie2-build` and minimap2 give the same bytes
whatever their thread count: PhiX built identically at 6 CPUs in the test bed and 2 on the
cluster, and the human reference at 8 CPUs as at 16 (2026-11-10). So the lock's tree digest
holds for a build at any site, and nothing is deposited on Zenodo. An upstream URL that
disappears is the remaining risk.

## What "same output" means

gnoto promises identical ingredients everywhere, identical core tables on the same
hardware, and core tables equal within a tolerance elsewhere.

| Level | Promise | How it's checked |
| --- | --- | --- |
| Ingredients | Commit, images, databases and inputs match the record | Before the run, by digest |
| Same hardware | Core tables are byte-identical | Output checksums compared at the end of a re-run |
| Other hardware | Core tables are equal within a tolerance | When checksums differ, one numeric comparison reports each table's largest relative difference |
| Reports and logs | None, because they embed timestamps | Not compared |

**No hardware detection.** A re-run or selftest doesn't try to work out whether it's on
the same hardware. It reports "identical" when checksums match. Otherwise it runs one
generic comparison over every numeric cell of each core table, and reports the largest
relative difference. It only reports: a difference fails nothing.

**The comparison.** `lib/outputs.sh` matches two tables' rows by their first field, in
order where it repeats, and their columns by position, and compares every pair of
numeric cells as `|a - b| / max(|a|, |b|)`. It reports the largest, with its row, its
column's header and both values, and counts the numbers that differ, the rows only one
table has, and the text cells that differ. A comma-separated table is split on commas,
anything else on tabs. A table that isn't numeric, such as a FASTA, shows its changed
lines as rows only one has.

Each pipeline lists its core tables in `pipelines/<name>/stable-files`, one a line, as
paths under `results/` in which `*` and `?` match any characters, such as a sample's name.
A line may say how its file is read for the checksum: `sort`, its lines in byte order, for
rows whose order varies; `strip <regex>`, without the lines that match, such as a
timestamp; `drop <column>,...`, without the columns its header names, such as Nonpareil's in
`alpha_diversity.tsv`, whose k-mer mode takes no seed; `round <digits>`, with every number
rounded to that many significant digits, for sums whose last digit varies from run to
run, such as HUMAnN's; or `unordered`, as a table whose columns and rows come in any order, such as
taxprofiler's merges, which take their samples in the order their tasks ended: without the
lines above its header, the first line with the most fields, with every column after the
first in its header's order, and its rows sorted. Some tools don't repeat a value to its
last digit from run to run, even on one node, and those modes keep such a value from making
the whole table differ. A step that writes reads is kept to their input order, as bowtie2's
`--reorder` does in both pipelines' host removal, since a later tool's counts can follow the
order it reads them in. A table gnoto writes sorts its rows, and the lists within its cells,
rather than keep an order a merge or a tool gave them, which can follow the order tasks
ended in. A `.gz` file is read decompressed, and the
comparison reads the same text. The published file is left as it is. That list comes from
a test:

1. Run each pipeline on its fixtures, the public datasets listed in [fixtures.md](fixtures.md).
2. Run it again unchanged, then once more with a different `slurm.max_cpus`.
3. Compare checksums, and sort each output into stable, stable after sorting its rows or
   removing a timestamp, or unstable with a known cause.

`test/testbed/checks/repeat.sh` runs it for a pipeline's fixture jobs, and
`classify-outputs.sh` sorts the files. Each `stable-files` names what it leaves out, and
why.

The same fixture jobs are run by `gnoto selftest`, which only runs them and reports. It
changes nothing. `pipelines/<name>/selftest.yaml` lists a pipeline's jobs, each with its
samples, as fixture files under `core.db_dir`, and its options as `gnoto start` takes them,
and `pipelines/<name>/selftest/<job>/` holds the reference copy of each job's core tables,
under their paths in `results/`. The tables themselves, not only their checksums, are the
reference, so that a table that differs can be compared number by number, and a commit
that changes one shows how in its diff.

- **`gnoto selftest`** checks an install. It compares each job's core tables with the
  current release's reference tables, by checksum, and runs the numeric comparison on any
  table that differs.
- **`gnoto selftest --dev`** checks a release candidate. It runs the install's own files, as
  `start --dev` does, and reports which pipelines' core tables differ from the last
  release's, which a commit ID alone can't tell you. It reads the last release's reference
  tables from its tag, fetched into the version cache, because the working tree's copy may
  already be edited. Until there's a release, it compares with `main`'s tip. When a
  difference is intended, the maintainer copies the run's tables, which the report keeps,
  into `pipelines/<name>/selftest/<job>/` by hand.

**How selftest runs.** It checks every job as `lint` does, offers in one prompt to fetch
whatever databases and fixtures they lack, with the size each pipeline needs, and copies
the reference tables it compares with into `<data_dir>/selftest/<id>/`, so `prune` can't
take them away. It then submits the jobs as runs that carry the selftest's id, which skip
Wrike, Publish and expiry, and returns at once. A report job, submitted after every run's
followup, waits for them all, compares each completed run's core tables with the
reference, writes `report.txt` and `report.yaml`, copies each run's core tables into
`tables/<pipeline>/<job>/`, and removes the runs, keeping their history. `status` lists the
selftests of the last 7 days. A fresh install needs every pipeline's databases first,
which come to hundreds of GB. `gnoto selftest ampliseq` is the quick check. Its jobs all
start at once, so a single node holds them only if it has room for every head job and
their tasks together.

**CPU limits could break the rule.** `slurm.max_cpus` lives in site config. If the test
shows that thread count changes a core table, that task's CPU count gets fixed in the
pipeline's own config, and `lint` refuses a `slurm.max_cpus` below it. The fix covers every
retry as well, because nf-core's retries often raise `task.cpus` with `task.attempt`.

## Public release

- **Name:** the repo and the command are `gnoto`, said "NO-toe", from gnotobiotic.
  [A gnotobiotic organism](https://en.wikipedia.org/wiki/Gnotobiosis) is one where
  everything living in or on it has been identified, which describes a run where every
  input is known. The exact name was free on PyPI, npm, crates.io, conda-forge, Bioconda
  and Debian when checked on 2026-11-04.
- **Repo:** [`cmmr/gnoto`](https://github.com/cmmr/gnoto) is a new public repo that shares
  no history with `cmmr/nextflow`. The docs site will be `cmmr.github.io/gnoto/`.
- **Licence:** MIT, already in `LICENSE`, matching ampliseq, taxprofiler and
  [the rest of nf-core](https://nf-co.re/docs/guidelines/pipelines/requirements/mit_license).
  The copyright holder is the Alkek Center for Metagenomics and Microbiome Research
  (CMMR).
- **What stays out:** this repo is public from its first commit, so no secrets, Wrike
  object IDs, Globus UUIDs, site hostnames or personal email addresses get committed.
  [migration.md](migration.md) lists what needs cleaning as files are copied across.

## Not yet verified

Phases 1 to 6 of [migration.md](migration.md) have been built: the image and the helper, the
restructure, the job core, the version cache, the lock files and determinism. Their test results are in
each phase's notes there. Three questions this list held are answered. Every module at the
pinned ampliseq and taxprofiler commits names one Docker-style address that can be read,
none built from an expression, and each is in its registry. gnoto's image gets the same
registry digest wherever it's built, while a copy made with `--preserve-digests` keeps its
digest. And ampliseq, taxprofiler and biobakery all run on the cluster with every image pulled
by digest, Apptainer 1.5.3 doing it through the stand-in, but for Seqera's pixi-built images,
which run from their Apptainer files by SHA-256, as the notes on `containers.config` say.

- **The helper:** running Nextflow's driver in the image through stand-ins isn't the
  usual setup, and
  [the common advice keeps it on the host](https://docs.seqera.io/nextflow/executor/slurm).
  It works in the local Slurm and Apptainer test bed and on CMMR's cluster, signals and
  environment included, and ampliseq runs through it on both.
- **Image size:** the AWS CLI and Java are large. The image is 760 MB as a `.sif`. Its first
  pull isn't slow: on the cluster, `gnoto upgrade`, pulling it from GHCR and running the new
  version's `lint`, took 34 seconds, and a new install's first command in the test bed 2
  minutes 51 seconds. Whether its size matters elsewhere, such as in a Zenodo bundle, is open.
- **Zenodo fit:** the real size of each image bundle.
- **Get the data on the real collection:** whether the `?download` link serves a zip in
  the browser to an identity with a permission of its own once it signs in, whether a
  granted identity listing `<run_prefix>/` sees other runs' folders (their uids alone,
  which give no access), and that the dashboards' app, registered as a public client,
  returns to `access.html`.
- **Large zips on S3:** CloudFront caches a response only up to 50 GB
  ([quotas](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/cloudfront-limits.html)),
  so a bigger deliverables zip needs a download test, or a link straight to S3. Deferred
  by Daniel on 2026-11-05.
- **Reproducibility itself:** which outputs are stable, including how thread count affects
  them, and whether built references rebuild identically. ampliseq's DADA2 tables for
  `16s-v4` came out byte-identical in the local test bed and on the cluster, with the same
  CPU limits, and in phase 6 every one of its core tables repeated across two runs at 4 CPUs
  and one at 2. The pplace, 16S and PhiX references rebuild identically across sites, and
  PhiX across CPU counts. Nonpareil's k-mer mode takes no seed, so its values are left out
  of the comparison. The human host reference rebuilt at 8 CPUs matched its build at 16.
  Still open: the shotgun pipelines' other outputs.
- **Trademark outside the US:** a USPTO search on 2026-11-05 found no GNOTO mark. The
  nearest was GNOTO-SAFE, a live registration for cardboard containers held by Charles
  River Laboratories. That was a knockout search, not a legal clearance, and no other
  country's register was checked.
