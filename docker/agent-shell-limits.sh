# Sourced by every non-interactive bash through BASH_ENV (set in the Dockerfile).
#
# pi has no default time limit on the shell commands an agent runs, so one stuck command holds the task
# until the 48 h capability timeout: an agent once looped for hours in a PDF parser it had written itself.
# For a command the agent runs (bash -c whose parent is the agent's node process), this re-runs the
# command under a CPU-time and a wall-clock limit and explains a stop. Nextflow's task scripts and any
# bash the command starts itself have another parent and are left alone.
# The parent is recognised by its executable: node names its main thread MainThread, so /proc/<pid>/comm
# is not "node". SDRF_SHELL_PROC (default /proc) lets the tests use a fake /proc.
__exe=$(readlink "${SDRF_SHELL_PROC:-/proc}/$PPID/exe" 2>/dev/null)
if [ -z "${SDRF_SHELL_LIMITED:-}" ] && [ -n "${BASH_EXECUTION_STRING:-}" ] \
    && { [ -n "${SDRF_SHELL_LIMIT_FORCE:-}" ] || [ "${__exe##*/}" = node ]; }; then
    export SDRF_SHELL_LIMITED=1
    __cpu=${AGENT_CPU_SECONDS:-900}
    __wall=${AGENT_WALL_SECONDS:-2700}
    # Soft limit below the hard one: at the soft limit Linux sends SIGXCPU (exit 152, reported as a CPU stop);
    # with equal limits it sends SIGKILL (137), which reads as a wall-clock stop.
    ulimit -H -t "$((__cpu + 10))" 2>/dev/null; ulimit -S -t "$__cpu"
    timeout --kill-after=10 "$__wall" "${SDRF_SHELL_INNER:-/bin/bash}" -c "$BASH_EXECUTION_STRING"
    __rc=$?
    __hint="Do not write your own parser for a file format: for a PDF run 'pdftotext -layout <file.pdf> <out.txt>'. Break long work into smaller commands, and read only the head of a large file."
    case $__rc in
        124|137) echo "agent shell limit: the command was stopped after $__wall s (wall clock). $__hint" >&2 ;;
        152|158) echo "agent shell limit: the command was stopped after $__cpu s of CPU time. $__hint" >&2 ;;
    esac
    exit $__rc
fi
unset __exe
