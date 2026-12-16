/* Age of Performance - fix DLL for Age of Wonders 4 (v2.3.0)
 *
 * Three independent fixes plus one experimental option. Each one can be switched off in AgeOfPerformance.ini and has its
 * own safety net: if anything does not match (other game build, unexpected bytes), only that part stays off and the game
 * runs unmodified.
 *
 *  1. World map fix (KEEPALIVE, FREEZE): when the camera pans away from an army, the game destroys the army's model
 *     (TStackE::UpdateModelPresence -> TStackE::DestroyModel) and rebuilds it from scratch when the army comes back into
 *     view, including the full animation controller graph (~90 animation sources per army). Every rebuild costs two frames
 *     of 110-125 ms on the main thread. The hook keeps the model of an army that leaves the view and freezes its animation
 *     while it is off-screen (the game would otherwise keep animating every existing army, visible or not, which costs
 *     ~33 % frame time). When the army comes back, the original animation flag is restored.
 *     When the table of kept armies is full (KEEPALIVE_MAX), the army that has been off-screen the longest is thawed and
 *     handed back to the game's own TStackE::UpdateModelPresence, which then destroys its model as it normally would
 *     (least recently seen first, v2.2). Before that the army object is checked: it must still carry the TStackE vftable
 *     and the same model; otherwise the entry is only forgotten.
 *  2. XInput throttle (XINPUT_THROTTLE, XINPUT_PAUSE_MS): the game polls all four XInput slots every frame. Under Proton,
 *     xinput1_4!XInputGetState calls getenv("SteamGameId") on every call and Wine's getenv is slow (1.3-1.5 ms per frame).
 *     Once a slot reports "not connected", the hook answers ERROR_DEVICE_NOT_CONNECTED itself for XINPUT_PAUSE_MS.
 *     Connected controllers are polled normally on every call; a newly plugged-in controller is seen after at most
 *     XINPUT_PAUSE_MS.
 *  3. Binding prefilter (BINDING_PREFILTER): Noesis calls BindingExpression::OnNotifyPropertyChanged (Noesis+0x43350) for
 *     EVERY binding attached to the sender of a property change (unit banners: ~262 bindings per notification, ~25,000
 *     calls per frame in large battles, 99 % of them without effect). The hook only calls the original when it could do
 *     something: symbol 0 ("all properties"), the indexer symbol, or a path entry whose source is the sender and whose
 *     property is either unset or equal to the notified property. In every other case the original runs through the same
 *     comparisons and returns without effect (verified by disassembly), so the UI looks exactly the same.
 *  4. Binding dispatch cache (BINDING_DISPATCH_CACHE, v2.3, EXPERIMENTAL, off by default): for subscriber lists of 32
 *     or more entries, Noesis' event dispatcher (Noesis+0x2db60) only calls the entries that can react to the notified
 *     property, remembered per (event, sender, property) and re-checked whenever the subscriber list changes.
 *     DISPATCH_VERIFY=1 is a test mode that checks every cached dispatch against the full check and reports mismatches in
 *     the status file. Tested 2026-12-16: 0 mismatches in 2.3 million checked dispatches, 98 % fewer handler calls, but no
 *     measurable change in frame time (large battle replay, 2 + 2 runs), so it stays off.
 *
 * Loading: the DLL is a proxy for version.dll (AOW4.exe imports VERSION.dll). Put it next to AOW4.exe. Under Wine/Proton
 * the launch option WINEDLLOVERRIDES="version=n,b" is required. Disable everything: environment variable AOP_DISABLE=1,
 * or remove the DLL. Configuration and the only output file live next to the DLL:
 *   AgeOfPerformance.ini         settings (optional, defaults below)
 *   AgeOfPerformance-status.txt  rewritten at every game start; which parts are active, plus a summary every 5 minutes
 *
 * World map fix: AOW4.exe builds 127390 (PE TimeDateStamp 0x6afc4f9b) and 127936 (0x6b18160d), see table `builds`.
 * Other two fixes: Noesis.dll TimeDateStamp 0x6707ea85 (unchanged in both game builds). */
#include <windows.h>
#include <stdio.h>
#include <stdint.h>
#include <intrin.h>
#include "MinHook.h"

#define AOP_VERSION "2.3.0"

void *g_real[14];                 /* used by fix-stubs.S (proxy exports) */
static void *g_tramp[2];
static FILE *g_st;
static wchar_t g_dir[MAX_PATH];   /* folder of this DLL (= game folder), with trailing backslash */
static uint8_t *g_exe;            /* actual base address of AOW4.exe (ASLR-safe) */
static void status(const char *fmt, ...);

/* Supported game builds. Function bodies and object layout were compared instruction by instruction between the builds
 * (tools/perf-auswertung/build-abgleich.py): only the addresses moved. vft = TStackE vftable (RTTI), used for the
 * liveness check before an eviction. */
static const struct build { uint32_t ts; const char *name; uint32_t rva_upd, rva_destroy, rva_vft; } builds[] = {
    {0x6afc4f9bu, "1.17004.127390", 0xe591e0, 0xe24a20, 0x1c9e768},
    {0x6b18160du, "1.017.005.127936", 0xe5b130, 0xe26b00, 0x1ca3c18},
};
static const struct build *g_build;

static void h_stackmodel(char *stack);
static void h_destroymodel(char *stack);
static struct { uint32_t rva; const char *name; void *hook; uint8_t expect[16]; } targets[2] = {
    {0, "TStackE::UpdateModelPresence (keep-alive)", (void *)h_stackmodel,
     {0x48,0x89,0x5c,0x24,0x08,0x48,0x89,0x6c,0x24,0x10,0x48,0x89,0x74,0x24,0x18,0x57}},
    {0, "TStackE::DestroyModel (drop entry)", (void *)h_destroymodel,
     {0x48,0x89,0x5c,0x24,0x08,0x57,0x48,0x83,0xec,0x20,0x48,0x83,0xb9,0x78,0x03,0x00}},
};

/* ---- 1. World map fix: keep-alive + freeze ----
 * TStackE (army) layout used here: [stack+0x378] = model M (0 = no model), [[stack+0x100]+0x64] = visibility state of the
 * army's hex cell (2 = in view, 1 = border, 0 = outside). Army view V = [M+0xe0]; animation entries I = [V+0x148][j],
 * count [V+0x150]; I+0x1e1 = "entry is animated" flag (only set when the view is built). */
#define KH 1024
#define KI 8
typedef struct { char *stack; uint64_t t0, M, V; int ni; uint64_t it[KI]; uint8_t o1e1[KI]; } kent_t;
static kent_t g_kh[KH];           /* open-addressing hash table of kept armies */
static int g_kn, g_keepalive, g_freeze = 1, g_keep_max = 256, g_evict = 1;
static double g_keep_s = -1;
static SRWLOCK g_klock = SRWLOCK_INIT;
static uint64_t g_tsc_hz, g_stack_vft;   /* g_stack_vft: absolute address of the TStackE vftable */
/* counters for the status file (only changed under g_klock, read without lock) */
static volatile uint64_t g_n_kept, g_n_back, g_n_recheck, g_n_evict, g_n_stale, g_n_full, g_n_destroyed;
static volatile int g_vft_bad;            /* 1 = an army did not carry the expected vftable: eviction switched off */
static int rdm(uint64_t a, void *d, size_t n) { SIZE_T g = 0; return a && ReadProcessMemory(GetCurrentProcess(), (void *)a, d, n, &g) && g == n; }
static int wrm(uint64_t a, const void *d, size_t n) { SIZE_T g = 0; return a && WriteProcessMemory(GetCurrentProcess(), (void *)a, d, n, &g) && g == n; }
static int kfind(char *st) {
    unsigned h = (unsigned)(((uintptr_t)st >> 4) * 2654435761u) & (KH - 1);
    for (int i = 0; i < KH; i++, h = (h + 1) & (KH - 1)) {
        if (g_kh[h].stack == st) return h;
        if (!g_kh[h].stack) return -1 - h;
    }
    return -1 - KH;
}
static void kdel(int h) {
    g_kh[h].stack = NULL; g_kn--;
    for (int j = (h + 1) & (KH - 1); g_kh[j].stack; j = (j + 1) & (KH - 1)) {
        kent_t e = g_kh[j]; g_kh[j].stack = NULL; g_kn--;
        int f = kfind(e.stack); g_kh[-1 - f] = e; g_kn++;
    }
}
static void kfreeze(kent_t *e) {   /* remember the animation flags of the army's view entries and clear them */
    e->ni = 0; e->M = *(uint64_t *)(e->stack + 0x378); e->V = 0;
    uint64_t items = 0; int32_t n = 0;
    if (!rdm(e->M + 0xe0, &e->V, 8) || !rdm(e->V + 0x148, &items, 8) || !rdm(e->V + 0x150, &n, 4) || n <= 0) return;
    for (int j = 0; j < n && e->ni < KI; j++) {
        uint64_t I = 0; uint8_t o = 0, z = 0;
        if (!rdm(items + 8 * j, &I, 8) || !I || !rdm(I + 0x1e1, &o, 1)) continue;
        e->it[e->ni] = I; e->o1e1[e->ni] = o; e->ni++;
        if (g_freeze && o) wrm(I + 0x1e1, &z, 1);
    }
}
static void kthaw(kent_t *e) {     /* restore the flags, but only if model, view and entries are still the same objects */
    uint64_t M = 0, V = 0, items = 0; int32_t n = 0;
    if (!e->ni || !rdm((uint64_t)(uintptr_t)e->stack + 0x378, &M, 8) || M != e->M || !rdm(M + 0xe0, &V, 8) || V != e->V) return;
    if (!rdm(V + 0x148, &items, 8) || !rdm(V + 0x150, &n, 4) || n <= 0 || n > 64) return;
    uint64_t cur[64]; if (!rdm(items, cur, (size_t)n * 8)) return;
    for (int k = 0; k < e->ni; k++) {
        int ok = 0; for (int j = 0; j < n; j++) if (cur[j] == e->it[k]) ok = 1;
        if (ok && g_freeze && e->o1e1[k]) wrm(e->it[k] + 0x1e1, &e->o1e1[k], 1);
    }
}
/* Is the kept army still alive and unchanged? A destroyed TStackE loses its vftable pointer at offset 0 (the destructor
 * writes the base class vftables, and all three allocators of the game put their free-list link there). */
static int kalive(const kent_t *e) {
    uint64_t vp = 0, M = 0;
    return rdm((uint64_t)(uintptr_t)e->stack, &vp, 8) && vp == g_stack_vft &&
           rdm((uint64_t)(uintptr_t)e->stack + 0x378, &M, 8) && M && M == e->M;
}
static int koldest(void) {
    int b = -1;
    for (int i = 0; i < KH; i++) if (g_kh[i].stack && (b < 0 || g_kh[i].t0 < g_kh[b].t0)) b = i;
    return b;
}
static void h_stackmodel(char *stack) {
    char *victim = NULL;
    if (g_keepalive && stack) {
        int has = *(void **)(stack + 0x378) != NULL;
        char *cell = *(char **)(stack + 0x100);
        int out = cell && *(int32_t *)(cell + 0x64) == 0;
        AcquireSRWLockExclusive(&g_klock);
        if (has && g_evict && *(uint64_t *)stack != g_stack_vft) { g_evict = 0; g_vft_bad = 1; }
        int f = kfind(stack);
        if (has && out) {          /* army with a model is outside the view: the game would destroy the model now */
            uint64_t now = __rdtsc();
            if (f >= 0) {
                g_n_recheck++;
                if (g_keep_s < 0 || (double)(now - g_kh[f].t0) < g_keep_s * g_tsc_hz) { ReleaseSRWLockExclusive(&g_klock); return; }
                kthaw(&g_kh[f]); kdel(f);   /* time limit reached: let the game destroy it */
            } else {
                /* table full: hand the army that has been off-screen the longest back to the game (v2.2) */
                for (int k = 0; k < 16 && g_evict && g_kn >= g_keep_max; k++) {
                    int o = koldest(); if (o < 0) break;
                    kent_t e = g_kh[o];
                    if (kalive(&e)) { kthaw(&g_kh[o]); kdel(o); victim = e.stack; g_n_evict++; break; }
                    kdel(o); g_n_stale++;   /* army object gone or model replaced: only forget the entry */
                }
                f = kfind(stack);           /* kdel moves entries: search again */
                if (f > -1 - KH && f < 0 && g_kn < g_keep_max) {
                    kent_t *e = &g_kh[-1 - f]; memset(e, 0, sizeof *e); e->stack = stack; e->t0 = now; g_kn++;
                    kfreeze(e); g_n_kept++;
                    ReleaseSRWLockExclusive(&g_klock);
                    /* outside the lock: the original may call DestroyModel (hooked, takes the lock) */
                    if (victim) ((void (*)(char *))g_tramp[0])(victim);
                    return;                 /* skip the original for this army: model stays, frozen */
                }
                g_n_full++;
            }
        } else if (f >= 0) {       /* army is back in view (or lost its model): unfreeze and forget */
            kthaw(&g_kh[f]); kdel(f); g_n_back++;
        }
        ReleaseSRWLockExclusive(&g_klock);
    }
    if (victim) ((void (*)(char *))g_tramp[0])(victim);
    ((void (*)(char *))g_tramp[0])(stack);
}
static void h_destroymodel(char *stack) {   /* model is destroyed (death, rebuild): drop the entry, write nothing back */
    if (stack) {
        AcquireSRWLockExclusive(&g_klock);
        int f = kfind(stack); if (f >= 0) { kdel(f); g_n_destroyed++; }
        ReleaseSRWLockExclusive(&g_klock);
    }
    ((void (*)(char *))g_tramp[1])(stack);
}

/* ---- 2. XInput throttle ---- */
static DWORD (WINAPI *o_xigs)(DWORD, void *);
static volatile uint64_t g_xi_next[4], g_xi_calls, g_xi_saved;
static uint64_t g_xi_pause_tsc;
static int g_xithrottle = 1; static double g_xi_pause_ms = 1000;
static DWORD WINAPI h_xigs(DWORD user, void *st) {
    g_xi_calls++;
    if (user < 4) {
        uint64_t now = __rdtsc();
        if (now < g_xi_next[user]) { g_xi_saved++; return ERROR_DEVICE_NOT_CONNECTED; }
        DWORD r = o_xigs(user, st);
        g_xi_next[user] = r == ERROR_DEVICE_NOT_CONNECTED ? now + g_xi_pause_tsc : 0;
        return r;
    }
    return o_xigs(user, st);
}
static int setup_xinput(void) {
    HMODULE x = GetModuleHandleA("xinput1_4.dll");
    void *p = x ? (void *)GetProcAddress(x, "XInputGetState") : NULL;
    if (!p) { status("XInput throttle NOT active: xinput1_4!XInputGetState not found"); return 0; }
    g_xi_pause_tsc = (uint64_t)(g_xi_pause_ms / 1000.0 * (double)g_tsc_hz);
    MH_STATUS s = MH_CreateHook(p, (void *)h_xigs, (void **)&o_xigs);
    if (s == MH_OK) s = MH_EnableHook(p);
    if (s != MH_OK) { status("XInput throttle NOT active: %s", MH_StatusToString(s)); return 0; }
    status("XInput throttle ACTIVE (disconnected slots are polled only every %g ms)", g_xi_pause_ms);
    return 1;
}

/* ---- 3. Binding prefilter (Noesis) ---- */
#define NOESIS_TS 0x6707ea85u          /* Noesis.dll of 2024-10-10 */
#define N_ONPC 0x43350u                /* BindingExpression::OnNotifyPropertyChanged(this, sender, args) */
#define N_ISYM 0x41ad5cu               /* indexer symbol the original compares with (cmp ebx,[rip+...] at +0x433eb) */
static void (*o_onpc)(char *, char *, const uint32_t *);
static const volatile uint32_t *g_isym;
static volatile uint64_t g_vf_calls, g_vf_skip;
static int g_prefilter = 1;
/* Would BindingExpression::OnNotifyPropertyChanged(self, sender, sym) do anything? 0 only where the disassembly shows that
 * the original returns without effect. */
static int onpc_needed(const char *self, const char *sender, uint32_t sym, uint32_t isym) {
    if (sym == 0 || isym == 0 || sym == isym) return 1;
    uint32_t n = *(volatile uint32_t *)(self + 0x58);           /* path entries: count [this+0x58] */
    const char *e = *(char *const volatile *)(self + 0x50);    /* 0x30 bytes each, starting at [this+0x50] */
    for (uint32_t i = 0; i < n; i++, e += 0x30) {
        if (*(char *const *)e != sender) continue;               /* source at +0 */
        const char *prop = *(const char *const *)(e + 0x10);     /* property at +0x10, its symbol at +8 */
        if (!prop || *(const uint32_t *)(prop + 8) == sym) return 1;
    }
    return 0;
}
static void h_onpc(char *self, char *sender, const uint32_t *args) {
    g_vf_calls++;
    if (args && !onpc_needed(self, sender, *args, *g_isym)) { g_vf_skip++; return; }   /* original would do nothing */
    o_onpc(self, sender, args);
}

/* ---- 4. Binding dispatch cache (v2.3, BINDING_DISPATCH_CACHE, experimental, off by default) ----
 * Idea: the prefilter above was estimated (call stacks) to cost ~1 ms per frame in large battles: Noesis' event
 * dispatcher (Noesis+0x2db60, the Invoke of a multicast delegate) calls the handler of every subscriber, ~262 per unit
 * banner, and the prefilter has to read every BindingExpression (scattered in memory) to see that 99 % of them have
 * nothing to do. This hook replaces the dispatcher loop for long subscriber lists: per (event, sender, property symbol) it
 * remembers which entries can react and calls only those. Everything else of the original is kept (reference count, "invoking" counter, deferred removal).
 * Delegate entries: 32 bytes, [+0] stub vftable, [+8] target object, [+0x10] member function; the binding stub has the
 * vftable Noesis+0x2b0170 and the function Noesis+0x43350. Entries of any other kind are always called.
 * The cache entry is only used for the same sender and an unchanged subscriber list: same count, same array, same
 * fingerprint over (vftable, target) of every entry (an entry removed during a dispatch gets another vftable). */
#define N_INVOKE 0x2db60u
#define N_COMPACT 0x1d5f0u
#define N_STUBVFT 0x2b0170u
#define DC_N 8192
#define DC_K 8
#define DC_MIN 32
typedef struct { const char *impl, *sender; uint32_t sym, n; const char *base; uint64_t fp; uint8_t k; uint16_t idx[DC_K]; } dc_t;
static dc_t g_dc[DC_N];
static void (*o_inv)(char *, char *, const uint32_t *);
static void (*g_compact)(char *);
static uint64_t g_stubvft, g_onpc_abs;
static int g_dispatch_cache = 0, g_dispatch_verify = 0;
static DWORD g_dc_tid;
static volatile uint64_t g_dc_calls, g_dc_hit, g_dc_fill, g_dc_unc, g_dc_saved, g_dv_checks, g_dv_bad;
static int dc_wanted(const char *e, const char *sender, uint32_t sym, uint32_t isym) {
    if (*(const uint64_t *)e != g_stubvft || *(const uint64_t *)(e + 0x10) != g_onpc_abs) return 1;
    const char *be = *(const char *const *)(e + 8);
    return !be || onpc_needed(be, sender, sym, isym);
}
static void h_inv(char *deleg, char *sender, const uint32_t *args) {
    char *impl = *(char **)(deleg + 8);
    uint32_t sym, isym = *g_isym, n;
    if (!impl || !args || (n = *(uint32_t *)(impl + 0x20)) < DC_MIN || n > 0xffff || (sym = *args) == 0 || isym == 0 || sym == isym ||
        GetCurrentThreadId() != g_dc_tid) { o_inv(deleg, sender, args); return; }
    g_dc_calls++;
    const char *base = *(const char **)(impl + 0x18);
    uint64_t fp = n;
    for (uint32_t i = 0; i < n; i++) {
        fp = (fp ^ *(const uint64_t *)(base + 32 * (size_t)i)) * 0x100000001b3ull;
        fp = (fp ^ *(const uint64_t *)(base + 32 * (size_t)i + 8)) * 0x100000001b3ull;
    }
    unsigned h = (unsigned)((((uintptr_t)impl >> 4) ^ (sym * 2654435761u)) * 2246822519u) & (DC_N - 1);
    dc_t *c = &g_dc[h];
    uint16_t idx[DC_K]; uint8_t k;
    if (c->impl == impl && c->sender == sender && c->sym == sym && c->n == n && c->base == base && c->fp == fp) {
        if (c->k > DC_K) { g_dc_unc++; o_inv(deleg, sender, args); return; }
        k = c->k; memcpy(idx, c->idx, sizeof idx); g_dc_hit++;
        if (g_dispatch_verify) {   /* test mode: would the full check call an entry that the cache leaves out? */
            g_dv_checks++;
            for (uint32_t i = 0, j = 0; i < n; i++) {
                if (j < k && idx[j] == i) { j++; continue; }
                if (dc_wanted(base + 32 * (size_t)i, sender, sym, isym)) g_dv_bad++;
            }
        }
    } else {
        k = 0;
        for (uint32_t i = 0; i < n && k <= DC_K; i++)
            if (dc_wanted(base + 32 * (size_t)i, sender, sym, isym)) { if (k < DC_K) idx[k] = (uint16_t)i; k++; }
        c->impl = impl; c->sender = sender; c->sym = sym; c->n = n; c->base = base; c->fp = fp; c->k = k;
        memcpy(c->idx, idx, sizeof idx);
        g_dc_fill++;
        if (k > DC_K) { g_dc_unc++; o_inv(deleg, sender, args); return; }
    }
    g_dc_saved += n - k;
    /* same protocol as the original: keep the list alive, mark it as being invoked, call, then deferred cleanup */
    char *rb = impl;
    _InterlockedIncrement((volatile long *)(rb + 8));
    (*(volatile uint16_t *)(rb + 0x10))++;
    char *rd = *(char **)(deleg + 8);
    for (uint8_t j = 0; j < k; j++) {
        char *e = *(char **)(rd + 0x18) + 32 * (size_t)idx[j];
        (*(void (**)(char *, char *, const uint32_t *))(*(char **)e + 0x28))(e, sender, args);
    }
    if (--*(volatile uint16_t *)(rb + 0x10) == 0 && *(volatile uint16_t *)(rb + 0x12) > 0) g_compact(rb);
    if (_InterlockedDecrement((volatile long *)(rb + 8)) == 0) (*(void (**)(char *))(*(char **)rb + 0x20))(rb);
}
static int setup_dispatch_cache(HMODULE h) {
    static const uint8_t ex_inv[16] = {0x40,0x53,0x48,0x83,0xec,0x40,0x48,0x8b,0x59,0x08,0x48,0x89,0x7c,0x24,0x38,0x4c};
    static const uint8_t ex_cmp[16] = {0x41,0x54,0x41,0x56,0x41,0x57,0x48,0x83,0xec,0x20,0x4c,0x8b,0x71,0x18,0x4c,0x8b};
    uint8_t *p = (uint8_t *)h + N_INVOKE;
    if (memcmp(p, ex_inv, 16) || memcmp((uint8_t *)h + N_COMPACT, ex_cmp, 16)) {
        status("Binding dispatch cache NOT active: bytes at Noesis+%#x / +%#x do not match", N_INVOKE, N_COMPACT); return 0; }
    /* the loop of the original must look as expected: count at [impl+0x20], array at [impl+0x18], call [vft+0x28] */
    static const uint8_t ex_loop[] = {0x48,0x8b,0x4f,0x18,0x4d,0x8b,0xc7,0x48,0x03,0xce,0x49,0x8b,0xd4,0x48,0x8b,0x01,0xff,0x50,0x28};
    if (memcmp(p + 0x60, ex_loop, sizeof ex_loop) || p[0x30] != 0x8b || p[0x31] != 0x47 || p[0x32] != 0x20) {
        status("Binding dispatch cache NOT active: dispatcher loop is not as expected"); return 0; }
    g_compact = (void (*)(char *))((uint8_t *)h + N_COMPACT);
    g_stubvft = (uint64_t)(uintptr_t)((uint8_t *)h + N_STUBVFT);
    g_onpc_abs = (uint64_t)(uintptr_t)((uint8_t *)h + N_ONPC);
    MH_STATUS s = MH_CreateHook(p, (void *)h_inv, (void **)&o_inv);
    if (s == MH_OK) s = MH_EnableHook(p);
    if (s != MH_OK) { status("Binding dispatch cache NOT active: %s", MH_StatusToString(s)); return 0; }
    status("Binding dispatch cache ACTIVE (Noesis+%#x, lists from %d subscribers%s)", N_INVOKE, DC_MIN,
           g_dispatch_verify ? ", VERIFY mode: every cached dispatch is checked against the full check" : "");
    return 1;
}
static int setup_prefilter(void) {
    HMODULE h = NULL;
    for (int t = 0; t < 600 && !(h = GetModuleHandleA("Noesis.dll")); t++) Sleep(100);
    if (!h) { status("Binding prefilter NOT active: Noesis.dll not loaded"); return 0; }
    IMAGE_NT_HEADERS64 *nt = (IMAGE_NT_HEADERS64 *)((char *)h + ((IMAGE_DOS_HEADER *)h)->e_lfanew);
    if (nt->FileHeader.TimeDateStamp != NOESIS_TS) {
        status("Binding prefilter NOT active: different Noesis.dll (TimeDateStamp %#lx instead of %#x)",
               (unsigned long)nt->FileHeader.TimeDateStamp, NOESIS_TS); return 0; }
    static const uint8_t expect[16] = {0x40,0x57,0x41,0x54,0x41,0x55,0x48,0x83,0xec,0x30,0xf6,0x41,0x79,0x40,0x4d,0x8b};
    uint8_t *p = (uint8_t *)h + N_ONPC;
    if (memcmp(p, expect, 16)) { status("Binding prefilter NOT active: bytes at Noesis+%#x do not match", N_ONPC); return 0; }
    /* the indexer comparison in the original must point to the same address: 3b 1d <rel32> at +0x9b, target = +0xa1 + rel32 */
    if (p[0x9b] != 0x3b || p[0x9c] != 0x1d || N_ONPC + 0xa1 + *(int32_t *)(p + 0x9d) != N_ISYM) {
        status("Binding prefilter NOT active: indexer comparison in the original is not as expected"); return 0; }
    g_isym = (const volatile uint32_t *)((char *)h + N_ISYM);
    MH_STATUS s = MH_CreateHook(p, (void *)h_onpc, (void **)&o_onpc);
    if (s == MH_OK) s = MH_EnableHook(p);
    if (s != MH_OK) { status("Binding prefilter NOT active: %s", MH_StatusToString(s)); return 0; }
    status("Binding prefilter ACTIVE (Noesis+%#x)", N_ONPC);
    if (g_dispatch_cache) setup_dispatch_cache(h);
    return 1;
}

/* ---- Settings (AgeOfPerformance.ini next to the DLL; NAME=value, # starts a comment) ---- */
static struct { char name[64]; double val; } g_ov[64];
static int g_nov;
static int find_ov(const char *n) { for (int i = 0; i < g_nov; i++) if (!_stricmp(g_ov[i].name, n)) return i; return -1; }
static double ov(const char *n, double d) { int i = find_ov(n); return i < 0 ? d : g_ov[i].val; }
static FILE *open_here(const wchar_t *name, const wchar_t *mode) {
    wchar_t p[MAX_PATH + 64];
    _snwprintf(p, sizeof p / sizeof *p, L"%ls%ls", g_dir, name); p[sizeof p / sizeof *p - 1] = 0;
    return _wfopen(p, mode);
}
static void read_ini(void) {
    FILE *f = open_here(L"AgeOfPerformance.ini", L"r");
    if (!f) return;
    char line[256];
    while (fgets(line, sizeof line, f) && g_nov < 64) {
        char *h = strchr(line, '#'); if (h) *h = 0;
        char *eq = strchr(line, '='); if (!eq) continue;
        *eq = 0; char *k = line, *v = eq + 1;
        while (*k == ' ' || *k == '\t') k++;
        for (char *e = k + strlen(k); e > k && (e[-1] == ' ' || e[-1] == '\t'); ) *--e = 0;
        if (!*k) continue;
        snprintf(g_ov[g_nov].name, 64, "%s", k); g_ov[g_nov].val = atof(v); g_nov++;
    }
    fclose(f);
}

/* ---- Status file (the only output) ---- */
static void status(const char *fmt, ...) {
    if (!g_st) return;
    SYSTEMTIME t; GetLocalTime(&t);
    fprintf(g_st, "%04d-%02d-%02d %02d:%02d:%02d ", t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute, t.wSecond);
    va_list ap; va_start(ap, fmt); vfprintf(g_st, fmt, ap); va_end(ap);
    fputc('\n', g_st); fflush(g_st);
}

/* ---- 1. World map fix: setup ---- */
static BOOL ready(int i) {
    MEMORY_BASIC_INFORMATION mi; const uint8_t *p = g_exe + targets[i].rva;
    if (!VirtualQuery(p, &mi, sizeof mi)) return FALSE;
    if (!(mi.Protect & (PAGE_EXECUTE | PAGE_EXECUTE_READ | PAGE_EXECUTE_READWRITE | PAGE_EXECUTE_WRITECOPY))) return FALSE;
    return memcmp(p, targets[i].expect, 16) == 0;
}
static int setup_worldmap(void) {
    g_exe = (uint8_t *)GetModuleHandleA(NULL);
    IMAGE_NT_HEADERS64 *nt = (IMAGE_NT_HEADERS64 *)(g_exe + ((IMAGE_DOS_HEADER *)g_exe)->e_lfanew);
    for (size_t i = 0; i < sizeof builds / sizeof *builds; i++)
        if (builds[i].ts == nt->FileHeader.TimeDateStamp) g_build = &builds[i];
    if (!g_build) {
        status("World map fix NOT active: unknown game build (update?), AOW4.exe TimeDateStamp %#lx",
               (unsigned long)nt->FileHeader.TimeDateStamp);
        return 0;
    }
    targets[0].rva = g_build->rva_upd; targets[1].rva = g_build->rva_destroy;
    g_stack_vft = (uint64_t)(uintptr_t)(g_exe + g_build->rva_vft);
    int ok = 0;   /* the code section is encrypted on disk (SteamStub) and decrypted at the entry point: wait for it */
    for (int t = 0; t < 6000 && !ok; t++) { ok = ready(0) && ready(1); if (!ok) Sleep(100); }
    if (!ok) { status("World map fix NOT active: target bytes do not match (after 10 min)"); return 0; }
    Sleep(2000);
    for (int i = 0; i < 2; i++) {
        MH_STATUS s = MH_CreateHook(g_exe + targets[i].rva, targets[i].hook, &g_tramp[i]);
        if (s != MH_OK) { status("World map fix NOT active: hook %s: %s", targets[i].name, MH_StatusToString(s));
                          if (i) MH_RemoveHook(g_exe + targets[0].rva);
                          return 0; }
    }
    MH_STATUS s = MH_EnableHook(g_exe + targets[0].rva);
    if (s == MH_OK) s = MH_EnableHook(g_exe + targets[1].rva);
    if (s != MH_OK) { status("World map fix NOT active: enabling hooks: %s", MH_StatusToString(s)); return 0; }
    status("World map fix ACTIVE for build %s (keep-alive on, freeze %s, max. %d armies, eviction %s, time limit %g s "
           "[-1 = unlimited], AOW4.exe at %p)", g_build->name, g_freeze ? "on" : "OFF", g_keep_max, g_evict ? "on" : "OFF",
           g_keep_s, (void *)g_exe);
    return 1;
}

static DWORD WINAPI worker(LPVOID unused) {
    (void)unused;
    { uint64_t q0, q1, t0, t1; LARGE_INTEGER f; QueryPerformanceFrequency(&f);
      t0 = __rdtsc(); QueryPerformanceCounter((LARGE_INTEGER *)&q0); Sleep(50); t1 = __rdtsc(); QueryPerformanceCounter((LARGE_INTEGER *)&q1);
      g_tsc_hz = (uint64_t)((double)(t1 - t0) * f.QuadPart / (double)(q1 - q0)); }
    if (MH_Initialize() != MH_OK) { status("MinHook initialisation failed, NOTHING active"); goto done; }
    int xi = g_xithrottle && setup_xinput();
    int vf = g_prefilter && setup_prefilter();
    int wk = g_keepalive && setup_worldmap();
    if (!xi && !vf && !wk) { status("No part active"); goto done; }
    /* summary every 5 minutes (counters are approximate: no lock, updates from several threads possible) */
    for (int m = 5; ; m += 5) {
        Sleep(300000);
        uint64_t xc = g_xi_calls, xs = g_xi_saved, vc = g_vf_calls, vs = g_vf_skip;
        status("Summary after %d min: XInput %llu calls, %llu throttled (%.1f %%); prefilter %llu calls, %llu skipped "
               "(%.1f %%); world map %d armies kept", m, (unsigned long long)xc, (unsigned long long)xs,
               xc ? 100.0 * xs / xc : 0.0, (unsigned long long)vc, (unsigned long long)vs, vc ? 100.0 * vs / vc : 0.0, g_kn);
        if (g_dc_tid && o_inv) {
            uint64_t dcc = g_dc_calls;
            status("  dispatch cache: %llu long dispatches, %.1f %% from cache, %llu rebuilt, %llu not cacheable, "
                   "%llu handler calls saved%s", (unsigned long long)dcc, dcc ? 100.0 * g_dc_hit / dcc : 0.0,
                   (unsigned long long)g_dc_fill, (unsigned long long)g_dc_unc, (unsigned long long)g_dc_saved, "");
            if (g_dispatch_verify)
                status("  dispatch cache VERIFY: %llu cached dispatches checked, %llu entries that the full check would have "
                       "called were left out%s", (unsigned long long)g_dv_checks, (unsigned long long)g_dv_bad,
                       g_dv_bad ? " (MISMATCH)" : " (no mismatch)");
        }
        if (wk) status("  world map details: %llu times kept, %llu came back into view, %llu re-checks while kept, "
                       "%llu evicted (table full), %llu stale entries dropped, %llu dropped by DestroyModel, "
                       "%llu times full without eviction%s", (unsigned long long)g_n_kept, (unsigned long long)g_n_back,
                       (unsigned long long)g_n_recheck, (unsigned long long)g_n_evict, (unsigned long long)g_n_stale,
                       (unsigned long long)g_n_destroyed, (unsigned long long)g_n_full,
                       g_vft_bad ? "; EVICTION SWITCHED OFF: army without the expected vftable" : "");
    }
done:
    if (g_st) { fclose(g_st); g_st = NULL; }
    return 0;
}

static const char *real_names[14] = {
    "GetFileVersionInfoA", "GetFileVersionInfoExA", "GetFileVersionInfoExW", "GetFileVersionInfoSizeA",
    "GetFileVersionInfoSizeExA", "GetFileVersionInfoSizeExW", "GetFileVersionInfoSizeW", "GetFileVersionInfoW",
    "VerFindFileA", "VerFindFileW", "VerInstallFileA", "VerInstallFileW", "VerQueryValueA", "VerQueryValueW"};

BOOL WINAPI DllMain(HINSTANCE inst, DWORD reason, LPVOID res) {
    (void)res;
    if (reason != DLL_PROCESS_ATTACH) return TRUE;
    DisableThreadLibraryCalls(inst);
    /* forward the version.dll exports to the real system DLL */
    char p[MAX_PATH];
    GetSystemDirectoryA(p, MAX_PATH); strcat(p, "\\version.dll");
    HMODULE h = LoadLibraryA(p);
    for (int i = 0; i < 14; i++) g_real[i] = h ? (void *)GetProcAddress(h, real_names[i]) : NULL;
    /* only inside the game itself, not in the launcher or editors */
    char e[8];
    BOOL off = GetEnvironmentVariableA("AOP_DISABLE", e, sizeof e) && e[0] == '1';
    char me[MAX_PATH]; GetModuleFileNameA(NULL, me, MAX_PATH);
    const char *b = strrchr(me, '\\'); b = b ? b + 1 : me;
    if (off || _stricmp(b, "AOW4.exe") != 0) return TRUE;
    DWORD n = GetModuleFileNameW(inst, g_dir, MAX_PATH);
    if (!n || n >= MAX_PATH) return TRUE;
    wchar_t *s = wcsrchr(g_dir, L'\\'); if (s) s[1] = 0; else g_dir[0] = 0;
    read_ini();
    g_keepalive = ov("KEEPALIVE", 1) != 0;
    g_freeze = ov("FREEZE", 1) != 0;
    g_keep_s = ov("KEEPALIVE_S", -1);
    g_keep_max = (int)ov("KEEPALIVE_MAX", 256); if (g_keep_max > KH / 2) g_keep_max = KH / 2;
    if (g_keep_max < 1) g_keep_max = 1;
    g_evict = ov("EVICT", 1) != 0;
    g_xithrottle = ov("XINPUT_THROTTLE", 1) != 0;
    g_xi_pause_ms = ov("XINPUT_PAUSE_MS", 1000); if (g_xi_pause_ms < 0) g_xi_pause_ms = 0;
    g_prefilter = ov("BINDING_PREFILTER", 1) != 0;
    g_dispatch_cache = ov("BINDING_DISPATCH_CACHE", 0) != 0;   /* experimental, see 4. */
    g_dispatch_verify = ov("DISPATCH_VERIFY", 0) != 0;
    g_dc_tid = GetCurrentThreadId();   /* DllMain runs on the game's main thread, which also runs the UI */
    g_st = open_here(L"AgeOfPerformance-status.txt", L"w");
    status("Age of Performance fix DLL v" AOP_VERSION " loaded (world map fix %s, XInput throttle %s, binding prefilter %s)",
           g_keepalive ? "on" : "OFF", g_xithrottle ? "on" : "OFF", g_prefilter ? "on" : "OFF");
    if (!g_keepalive && !g_xithrottle && !g_prefilter) { if (g_st) fclose(g_st); g_st = NULL; return TRUE; }
    CloseHandle(CreateThread(NULL, 0, worker, NULL, 0, NULL));
    return TRUE;
}
