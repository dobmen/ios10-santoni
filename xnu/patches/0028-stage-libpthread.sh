#!/bin/bash
# Stage Apple's open-source libpthread-301.1.6 (paired with xnu-4570.1.46)
# into bsd/kern/santoni_libpthread/ for built-in pthread + workqueue support.
set -euo pipefail

[[ "${MACHINE_CONFIG:-}" == SANTONI ]] || exit 0
[[ -f bsd/kern/pthread_shims.c ]] || exit 1

target="bsd/kern/santoni_libpthread"
if [[ -d "$target" ]]; then
    echo "libpthread already staged at $target"
    exit 0
fi

# libpthread-301.1.6 (macOS 10.13.0 / xnu-4570.1.46) immutable commit
pthread_sha=223ca0020c48583d2eb7f17d1d7a2ef0dbbd8135
if [[ -d /root/work/libpthread-301/.git ]] && \
   [[ "$(git -C /root/work/libpthread-301 rev-parse HEAD 2>/dev/null || true)" == "$pthread_sha" ]]; then
    pthread_src=/root/work/libpthread-301
else
    pthread_tmp=$(mktemp -d)
    trap 'rm -rf "$pthread_tmp"' EXIT
    git init -q "$pthread_tmp"
    git -C "$pthread_tmp" fetch -q --depth 1 \
        https://github.com/apple-oss-distributions/libpthread "$pthread_sha"
    git -C "$pthread_tmp" checkout -q FETCH_HEAD
    [[ "$(git -C "$pthread_tmp" rev-parse HEAD)" == "$pthread_sha" ]]
    pthread_src="$pthread_tmp"
fi

python3 - "$pthread_src" "$target" <<'PY'
from pathlib import Path
import shutil
import sys

source = Path(sys.argv[1])
target = Path(sys.argv[2])
for directory in ("kern", "private", "pthread", "sys"):
    shutil.copytree(source / directory, target / directory)

def replace(rel, old, new, count=None):
    path = target / rel
    text = path.read_text()
    c = text.count(old)
    if c == 0 or (count is not None and c != count):
        raise SystemExit(f"libpthread-301 source mismatch in {rel}: found {c} of {old!r}")
    path.write_text(text.replace(old, new))

# 1. Explicit cast for vm_kernel_unslide_or_perm_external under strict kernel build
replace(
    "kern/kern_trace.h",
    "vm_kernel_unslide_or_perm_external(ptr, &unslid_ptr);",
    "vm_kernel_unslide_or_perm_external((vm_offset_t)ptr, &unslid_ptr);",
    1,
)

# 2. user_addr_t is an integer type; avoid NULL -> integer warnings/errors
replace("kern/kern_support.c", "user_addr_t kevent_list = NULL;", "user_addr_t kevent_list = 0;", 1)
replace("kern/kern_support.c", "kevent_list = NULL;", "kevent_list = 0;", 1)
replace(
    "kern/kern_support.c",
    "\t\t\t\t\tNULL, 0, kevent_list, kevent_count,",
    "\t\t\t\t\t0, 0, kevent_list, kevent_count,",
    2,
)
replace(
    "kern/kern_support.c",
    'panic(__func__ ": thread_set_wq_state failed: %d", error);',
    'panic("%s: thread_set_wq_state failed: %d", __func__, error);',
    2,
)

# 3. Restore ARM64 + AArch32 EL0 thread state setup in _bsdthread_create()
old_create = """#elif defined(__arm__)
\tarm_thread_state_t state = {
\t\t.pc = (int)pthread_kern->proc_get_threadstart(p),
\t\t.r[0] = (unsigned int)th_pthread,
\t\t.r[1] = (unsigned int)th_thport,
\t\t.r[2] = (unsigned int)user_func,
\t\t.r[3] = (unsigned int)user_funcarg,
\t\t.r[4] = (unsigned int)user_stack,
\t\t.r[5] = (unsigned int)flags,

\t\t/* Set r7 & lr to 0 for better back tracing */
\t\t.r[7] = 0,
\t\t.lr = 0,

\t\t/*
\t\t * set stack pointer
\t\t */
\t\t.sp = (int)((vm_offset_t)(th_stack-C_32_STK_ALIGN))
\t};

\t(void) pthread_kern->thread_set_wq_state32(th, (thread_state_t)&state);"""

new_create = """#elif defined(__arm__) || defined(__arm64__)
\tif (isLP64 == 0) {
\t\tarm_thread_state_t state = {
\t\t\t.pc = (uint32_t)pthread_kern->proc_get_threadstart(p),
\t\t\t.r[0] = (uint32_t)th_pthread,
\t\t\t.r[1] = (uint32_t)th_thport,
\t\t\t.r[2] = (uint32_t)user_func,
\t\t\t.r[3] = (uint32_t)user_funcarg,
\t\t\t.r[4] = (uint32_t)user_stack,
\t\t\t.r[5] = (uint32_t)flags,
\t\t\t.r[7] = 0,
\t\t\t.lr = 0,
\t\t\t.sp = (uint32_t)((vm_offset_t)(th_stack - C_32_STK_ALIGN))
\t\t};
\t\terror = pthread_kern->thread_set_wq_state32(th, (thread_state_t)&state);
\t\tif (error != KERN_SUCCESS) {
\t\t\terror = EINVAL;
\t\t\tgoto out;
\t\t}
\t} else {
\t\tarm_thread_state64_t state64 = {
\t\t\t.pc = (uint64_t)pthread_kern->proc_get_threadstart(p),
\t\t\t.x[0] = (uint64_t)th_pthread,
\t\t\t.x[1] = (uint64_t)th_thport,
\t\t\t.x[2] = (uint64_t)user_func,
\t\t\t.x[3] = (uint64_t)user_funcarg,
\t\t\t.x[4] = (uint64_t)user_stack,
\t\t\t.x[5] = (uint64_t)flags,
\t\t\t.fp = 0,
\t\t\t.lr = 0,
\t\t\t.sp = (uint64_t)(th_stack - C_64_REDZONE_LEN)
\t\t};
\t\terror = pthread_kern->thread_set_wq_state64(th, (thread_state_t)&state64);
\t\tif (error != KERN_SUCCESS) {
\t\t\terror = EINVAL;
\t\t\tgoto out;
\t\t}
\t}"""
replace("kern/kern_support.c", old_create, new_create, 1)

# 4. Restore ARM64 + AArch32 EL0 thread state setup in setup_wqthread()
old_wq = """#else
#error setup_wqthread  not defined for this architecture
#endif"""

new_wq = """#elif defined(__arm__) || defined(__arm64__)
\tif (proc_is64bit(p) == 0) {
\t\tarm_thread_state_t state = {
\t\t\t.pc = (uint32_t)wqstart_fnptr,
\t\t\t.r[0] = (uint32_t)pthread_self_addr,
\t\t\t.r[1] = (uint32_t)tl->th_thport,
\t\t\t.r[2] = (uint32_t)stack_bottom_addr,
\t\t\t.r[3] = (uint32_t)kevent_list,
\t\t\t.r[4] = (uint32_t)upcall_flags,
\t\t\t.r[5] = (uint32_t)kevent_count,
\t\t\t.r[7] = 0,
\t\t\t.lr = 0,
\t\t\t.sp = (uint32_t)((vm_offset_t)stack_top_addr)
\t\t};
\t\terror = pthread_kern->thread_set_wq_state32(th, (thread_state_t)&state);
\t\tif (error != KERN_SUCCESS) {
\t\t\tpanic("%s: thread_set_wq_state failed: %d", __func__, error);
\t\t}
\t} else {
\t\tarm_thread_state64_t state64 = {
\t\t\t.pc = (uint64_t)wqstart_fnptr,
\t\t\t.x[0] = (uint64_t)pthread_self_addr,
\t\t\t.x[1] = (uint64_t)tl->th_thport,
\t\t\t.x[2] = (uint64_t)stack_bottom_addr,
\t\t\t.x[3] = (uint64_t)kevent_list,
\t\t\t.x[4] = (uint64_t)upcall_flags,
\t\t\t.x[5] = (uint64_t)kevent_count,
\t\t\t.fp = 0,
\t\t\t.lr = 0,
\t\t\t.sp = (uint64_t)stack_top_addr
\t\t};
\t\terror = pthread_kern->thread_set_wq_state64(th, (thread_state_t)&state64);
\t\tif (error != KERN_SUCCESS) {
\t\t\tpanic("%s: thread_set_wq_state failed: %d", __func__, error);
\t\t}
\t}
#else
#error setup_wqthread  not defined for this architecture
#endif"""
replace("kern/kern_support.c", old_wq, new_wq, 1)
PY

if command -v xcrun >/dev/null 2>&1; then
    sdk=$(xcrun --sdk iphoneos --show-sdk-path 2>/dev/null || xcrun --sdk macosx --show-sdk-path)
    cp "$sdk/usr/include/TargetConditionals.h" "$target/"
fi
echo "Staged libpthread-301.1.6 ($pthread_sha) into $target"
