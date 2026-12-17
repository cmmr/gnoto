#
# containers.sh - Every container call gnoto's own scripts make: pulling a step
# image and running a command in it.
#
# Sourced by:  lib/env.sh
# Defines:     lock_image, container_sif, container_exec
# Requires:    apptainer, through its stand-in; flock; fail from
#              lib/utilities.sh, and lock_get from lib/params.sh
# Env:         CODE_DIR, DATA_DIR, DB_DIR, APPTAINER_BINDS and INPUT_ROOTS, from
#              lib/env.sh
#
# Images are pinned by digest in each pipeline's lock.yaml and pulled once into
# <data_dir>/images, under a lock and by rename. An image gnoto builds itself
# can instead be named as a bare <name>.sif, a file already in <data_dir>/images,
# until it's published to a registry.
#
# A step runs with no environment but LC_ALL=C.UTF-8 and TZ=UTC, and an empty
# home directory at a fixed path, so neither the caller's locale, R library or
# dotfiles nor their user name can change what it computes. Apptainer mounts
# the current directory, so steps run from the run directory.

STEP_HOME=/home/gnoto

# The address lock.yaml pins for one of a pipeline's step images
lock_image() {
    lock_get "$1" ".step_images.$2"
}

# The .sif for an image address, pulling it first if it isn't there. The address
# must name a digest, as <registry>/<image>@sha256:<64 hex digits>, or be a bare
# <name>.sif in <data_dir>/images, which is never pulled.
container_sif() {
    local address="${1#docker://}" sif

    if [[ "$1" =~ ^[A-Za-z0-9_][A-Za-z0-9._-]*\.sif$ ]]; then
        sif="$DATA_DIR/images/$1"
        [[ -f "$sif" ]] || fail "There's no image $sif. Build it from its recipe in images/."
        printf '%s' "$sif"
        return 0
    fi
    if [[ ! "$address" =~ ^[a-z0-9.-]+(:[0-9]+)?/[a-z0-9._/-]+@sha256:[0-9a-f]{64}$ ]]; then
        fail "\"$1\" doesn't name a container image by digest."
    fi
    sif="$DATA_DIR/images/${address//\//-}.sif"
    sif="${sif/@sha256:/@sha256-}"
    [[ -f "$sif" ]] && { printf '%s' "$sif"; return 0; }

    mkdir -p "$DATA_DIR/images" || fail "Can't create $DATA_DIR/images."
    (
        flock 9 || exit 1
        [[ -f "$sif" ]] && exit 0
        rm -f "$sif.tmp"
        apptainer pull "$sif.tmp" "docker://$address" >&2 || exit 1
        mv -f "$sif.tmp" "$sif"
    ) 9> "$sif.lock" || fail "Can't pull docker://$address."
    printf '%s' "$sif"
}

# The paths every container sees besides the data and database directories,
# comma-separated: apptainer.binds, and each of core.input_roots that's there,
# since Apptainer refuses to start with a missing path. The launcher binds the
# same ones.
container_binds() {
    local binds=${APPTAINER_BINDS:-} root bound roots=()
    binds=${binds// /}
    IFS=, read -ra roots <<< "${INPUT_ROOTS:-}"
    for root in ${roots[@]+"${roots[@]}"}; do
        root=${root%/}
        bound=,$DATA_DIR,$DB_DIR,$binds,
        [[ -n $root && -e $root && $bound != *",$root,"* && $bound != *",$root/,"* ]] || continue
        binds+=${binds:+,}$root
    done
    printf '%s' "$binds"
}

# Runs a command in an image: container_exec <address> [-B <path>]... <command> ...
# Binds the data and database directories and container_binds' paths, plus any
# -B paths, each at its own path. Returns the command's exit code.
container_exec() {
    local sif home status shared
    local binds=(-B "$DATA_DIR" -B "$DB_DIR")

    sif=$(container_sif "$1") || exit 1
    shift
    shared=$(container_binds)
    [[ -z $shared ]] || binds+=(-B "$shared")
    while [[ "${1:-}" == -B ]]; do
        binds+=(-B "$2")
        shift 2
    done

    home=$(mktemp -d "${TMPDIR:-/tmp}/gnoto-home.XXXXXX") || fail "Can't make a home directory for a step."
    status=0
    apptainer exec --cleanenv --home "$home:$STEP_HOME" --env LC_ALL=C.UTF-8 --env TZ=UTC \
        "${binds[@]}" "$sif" "$@" || status=$?
    rm -rf "$home"
    return $status
}
