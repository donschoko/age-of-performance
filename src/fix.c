/* Age of Performance - fix DLL for Age of Wonders 4 (v2.5.0)
 *
 * Six independent fixes plus one experimental option. Each one can be switched off in AgeOfPerformance.ini and has its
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
 *  5. Startup fix (TEXTURE_LIST, v2.5): while loading, the renderer appends one UpdateTexture command per texture to the
 *     END of a linked command list. For every single texture the game walks the whole list to find the end and to add 1 to
 *     the index of every command (AOW4+0xad21ee..0xad224c). The cost grows with the square of the number of textures:
 *     ~34 s of the ~80 s until the main menu on the test system, during which the main thread does nothing else. The fix
 *     remembers the end of the list and adds the index offset once when the function returns; list, order and indices are
 *     the same as before. TEXTURE_LIST_VERIFY=1 is a test mode that checks the list after every call.
 *  6. Fast text compare (FAST_TEXT, v2.5): the game's rich text parser calls _wcsnicmp and towlower very often. Under Wine
 *     each character goes through LCMapStringW (~11 % of the time the heroes screen needs to open). The hooks handle
 *     plain ASCII characters directly and pass everything else to the original.
 *  7. Pool search fix (POOL_SEARCH, v2.5): the renderer keeps the buckets of a hash table in a pool of 1,048,576 slots
 *     (EVirtualPoolT). When the table grows, the pool looks for a free range, e.g. 262,144 slots in a row. If a used slot
 *     is in the way, the game starts over at the next free slot and runs into the same used slot again, up to 100,000
 *     times: 9-12 s on the render thread while loading, during which the main thread waits. The fix continues behind the
 *     used slot. It finds the same range, because every start before it contains the used slot (compared with the original
 *     machine code, see data/startup-fix-build127936-2026-12-23.txt).
 *
 * Loading: the DLL is a proxy for version.dll (AOW4.exe imports VERSION.dll). Put it next to AOW4.exe. Under Wine/Proton
 * the launch option WINEDLLOVERRIDES="version=n,b" is required. Disable everything: environment variable AOP_DISABLE=1,
 * or remove the DLL. Configuration and the only output file live next to the DLL:
 *   AgeOfPerformance.ini         settings (optional, defaults below)
 *   AgeOfPerformance-status.txt  rewritten at every game start; which parts are active, plus a summary every 5 minutes
 *
 * World map fix, startup fix and pool search fix: AOW4.exe builds 127390 (PE TimeDateStamp 0x6afc4f9b) and 127936 (0x6b18160d), see table `builds`.
 * Binding fixes: Noesis.dll TimeDateStamp 0x6707ea85 (unchanged in both game builds). */
#include <windows.h>
#include <stdio.h>
#include <stdint.h>
#include <intrin.h>
#include "MinHook.h"

#define AOP_VERSION "2.5.0"

void *g_real[14];                 /* used by fix-stubs.S (proxy exports) */
static void *g_tramp[2];
static FILE *g_st;
static wchar_t g_dir[MAX_PATH];   /* folder of this DLL (= game folder), with trailing backslash */
static uint8_t *g_exe;            /* actual base address of AOW4.exe (ASLR-safe) */
static void status(const char *fmt, ...);

/* Supported game builds. Function bodies and object layout were compared instruction by instruction between the builds
 * (tools/perf-auswertung/build-abgleich.py): only the addresses moved. vft = TStackE vftable (RTTI), used for the
 * liveness check before an eviction. tex = function that queues the texture updates (startup fix),
 * pool = EVirtualPoolT::Allocate of the pool with 1,048,576 slots of 8 bytes (pool search fix). */
static const struct build { uint32_t ts; const char *name; uint32_t rva_upd, rva_destroy, rva_vft, rva_tex, rva_pool; } builds[] = {
    {0x6afc4f9bu, "1.17004.127390", 0xe591e0, 0xe24a20, 0x1c9e768, 0xad0bd0, 0xaaf6f0},
    {0x6b18160du, "1.017.005.127936", 0xe5b130, 0xe26b00, 0x1ca3c18, 0xad1d50, 0xab0870},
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

/* ---- 5. Startup fix: append to the render command list without walking it (v2.5) ----
 * Render context C: [C+0x2a8] = head of the command list (newest first), [C+0x2b0] = running counter. Command N:
 * [N+8] = next (older), [N+0x10] = previous (newer), [N+0x18] = index. Other commands are inserted at the head with index =
 * counter++; texture updates are appended at the end, which costs the game one walk over the list per texture (+1 on every
 * index, the new one gets the index the last one had).
 * Here all indices and the counter are kept K too low while the function runs (K = appended textures). A command that the
 * original code inserts at the head in between takes its index from the counter, so it is K too low as well. When the
 * function returns, K is added to everything once. Nothing that the function calls reads the list (call tree checked). */
#define TL_ENTRY 0x49eu            /* offset of the append code in the function: 0xad21ee - 0xad1d50 */
#define TL_LEN 0x5fu               /* length of the append code; execution continues right behind it */
#define TLQ(p, o) (*(char *volatile *)((p) + (o)))
#define TLD(p, o) (*(volatile uint32_t *)((p) + (o)))
typedef struct { char *volatile ctx; char *tail; uint32_t k, len; } tl_t;   /* len: statistics only */
static tl_t g_tl[8];               /* one slot per running call (normally only the main thread uses this function) */
void *g_tl_resume;                 /* used by fix-stubs.S */
extern void tl_stub(void);
static void (*o_tex)(char *, void *);
static int g_texlist = 1, g_texverify = 0;
static volatile uint64_t g_tl_n, g_tl_calls, g_tl_max, g_tl_steps, g_tl_slow, g_tl_checked, g_tl_bad;
void tl_append(char *ctx, char *n) {
    tl_t *t = NULL;
    for (int i = 0; i < 8; i++) if (g_tl[i].ctx == ctx) { t = &g_tl[i]; break; }
    char *head = TLQ(ctx, 0x2a8), *last = NULL;
    if (!t) {                      /* no slot (not expected): same work as the original */
        g_tl_slow++; TLD(ctx, 0x2b0)++;
        for (char *p = head; p; p = TLQ(p, 8)) { TLD(p, 0x18)++; last = p; }
        TLD(n, 0x18) = last ? TLD(last, 0x18) - 1 : 0;
    } else if (!head) {            /* empty list: nothing to shift, the counter really grows */
        TLD(ctx, 0x2b0)++; TLD(n, 0x18) = 0u - t->k; t->tail = n; t->len = 1;
    } else {
        last = t->tail;
        if (!last) { t->len = 0; for (char *p = head; p; p = TLQ(p, 8)) { last = p; t->len++; } }   /* first append of this call: find the end once */
        g_tl_steps += t->len++;        /* steps the original would have made (at least: commands inserted in between are not counted) */
        t->k++; TLD(n, 0x18) = TLD(last, 0x18) - 1; t->tail = n;
    }
    TLQ(n, 8) = NULL; TLQ(n, 0x10) = last;
    if (last) TLQ(last, 8) = n;
    if (!head) TLQ(ctx, 0x2a8) = n;
}
/* Test mode: state before the call, and check afterwards that list, order, indices and counter are what the original
 * algorithm produces (commands inserted at the head: index from the counter; appended: count down from the old last one). */
typedef struct { char *head, *tail; uint32_t n, count, ihead, itail; } tlsnap_t;
static tlsnap_t tl_snap(char *ctx) {
    tlsnap_t s = {TLQ(ctx, 0x2a8), NULL, 0, TLD(ctx, 0x2b0), 0, 0};
    for (char *p = s.head; p; p = TLQ(p, 8)) { s.tail = p; s.n++; }
    if (s.head) { s.ihead = TLD(s.head, 0x18); s.itail = TLD(s.tail, 0x18); }
    return s;
}
static int tl_check(char *ctx, const tlsnap_t *b, uint32_t k) {
    uint32_t n = 0, front = 0; int seen = 0; char *prev = NULL, *p = TLQ(ctx, 0x2a8);
    for (; p; prev = p, p = TLQ(p, 8), n++) {
        if (TLQ(p, 0x10) != prev) return 0;                                /* links */
        if (p == b->head) { seen = 1; if (TLD(p, 0x18) != b->ihead + k) return 0; }
        if (!seen) front++;
        if (b->tail && p == b->tail) {                                      /* old last one, then the appended ones */
            uint32_t want = b->itail + k, m = 0;
            if (TLD(p, 0x18) != want) return 0;
            for (char *q = TLQ(p, 8); q; q = TLQ(q, 8)) { m++; if (TLD(q, 0x18) != --want) return 0; }
            if (m != k) return 0;
        }
    }
    if (!b->head) return TLD(ctx, 0x2b0) == b->count + n && (!prev || TLD(prev, 0x18) == 0 || TLD(prev, 0x18) == b->count);
    return n == b->n + front + k && TLD(ctx, 0x2b0) == b->count + front + k;
}
static void h_tex(char *ctx, void *arg) {
    tl_t *t = NULL; tlsnap_t b; if (g_texverify) b = tl_snap(ctx);
    for (int i = 0; i < 8 && !t; i++) {
        if (g_tl[i].ctx == ctx) break;      /* nested call for the same context: the outer call does the shift */
        if (!InterlockedCompareExchangePointer((void *volatile *)&g_tl[i].ctx, ctx, NULL)) { t = &g_tl[i]; t->tail = NULL; t->k = 0; }
    }
    o_tex(ctx, arg);
    if (!t) return;
    uint32_t k = t->k;
    if (k) {
        for (char *p = TLQ(ctx, 0x2a8); p; p = TLQ(p, 8)) TLD(p, 0x18) += k;
        TLD(ctx, 0x2b0) += k;
        g_tl_n += k; g_tl_calls++; if (k > g_tl_max) g_tl_max = k;
    }
    t->tail = NULL; t->k = 0; t->ctx = NULL;
    if (g_texverify && k) { g_tl_checked++; if (!tl_check(ctx, &b, k)) g_tl_bad++; }
}

/* ---- 6. Fast text compare (v2.5) ----
 * _wcsnicmp and towlower of the C runtime. Lower case of an ASCII character is the same in every locale the runtime knows
 * (it uses the non-linguistic mapping), so only other characters need the original. */
static int (*o_wcsnicmp)(const wchar_t *, const wchar_t *, size_t);
static wint_t (*o_towlower)(wint_t);
static int g_fasttext = 1;
static inline unsigned lowa(unsigned c) { return c - 'A' < 26u ? c + 32 : c; }
static int h_wcsnicmp(const wchar_t *a, const wchar_t *b, size_t n) {
    if (!a || !b || n > 0x7fffffff) return o_wcsnicmp(a, b, n);
    for (; n; n--, a++, b++) {
        unsigned x = *a, y = *b;
        if ((x | y) >= 0x80) return o_wcsnicmp(a, b, n);
        x = lowa(x); y = lowa(y);
        if (x != y || !x) return (int)x - (int)y;
    }
    return 0;
}
static wint_t h_towlower(wint_t c) { return c < 0x80 ? (wint_t)lowa(c) : o_towlower(c); }
static int setup_fasttext(void) {
    HMODULE u = GetModuleHandleA("ucrtbase.dll");
    void *p = u ? (void *)GetProcAddress(u, "_wcsnicmp") : NULL, *q = u ? (void *)GetProcAddress(u, "towlower") : NULL;
    if (!p || !q) { status("Fast text compare NOT active: ucrtbase.dll functions not found"); return 0; }
    MH_STATUS s = MH_CreateHook(p, (void *)h_wcsnicmp, (void **)&o_wcsnicmp);
    if (s == MH_OK) s = MH_CreateHook(q, (void *)h_towlower, (void **)&o_towlower);
    if (s == MH_OK) s = MH_EnableHook(p);
    if (s == MH_OK) s = MH_EnableHook(q);
    if (s != MH_OK) { status("Fast text compare NOT active: %s", MH_StatusToString(s)); return 0; }
    status("Fast text compare ACTIVE (_wcsnicmp, towlower)");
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
static void find_build(void) {
    g_exe = (uint8_t *)GetModuleHandleA(NULL);
    IMAGE_NT_HEADERS64 *nt = (IMAGE_NT_HEADERS64 *)(g_exe + ((IMAGE_DOS_HEADER *)g_exe)->e_lfanew);
    for (size_t i = 0; i < sizeof builds / sizeof *builds; i++)
        if (builds[i].ts == nt->FileHeader.TimeDateStamp) g_build = &builds[i];
    if (!g_build) status("Unknown game build (update?), AOW4.exe TimeDateStamp %#lx: world map fix, startup fix and pool search fix NOT active",
                         (unsigned long)nt->FileHeader.TimeDateStamp);
}
/* ---- 5. Startup fix: setup (before the world map fix, the texture commands are queued early) ---- */
static int setup_texlist(void) {
    static const uint8_t ex_head[] = {0x48,0x89,0x54,0x24,0x10,0x48,0x89,0x4c,0x24,0x08,0x53,0x55,0x56,0x57,0x41,0x54,
        0x41,0x55,0x41,0x56,0x41,0x57,0x48,0x81,0xec,0xd8,0x00,0x00,0x00,0x4c,0x8b,0xe2,0x4c,0x8b,0xe9};
    static const uint8_t ex_app[TL_LEN] = {   /* the complete append code that is replaced */
        0x41,0xff,0x85,0xb0,0x02,0x00,0x00,0x49,0x8b,0x85,0xa8,0x02,0x00,0x00,0x33,0xed,0x8b,0xcd,0x48,0x85,0xc0,0x74,0x1a,
        0x66,0x66,0x66,0x0f,0x1f,0x84,0x00,0x00,0x00,0x00,0x00,0xff,0x40,0x18,0x48,0x8b,0xc8,0x48,0x8b,0x40,0x08,0x48,0x85,
        0xc0,0x75,0xf1,0x48,0x89,0x6b,0x08,0x48,0x89,0x4b,0x10,0x48,0x85,0xc9,0x74,0x0e,0x8b,0x41,0x18,0xff,0xc8,0x89,0x43,
        0x18,0x48,0x89,0x59,0x08,0xeb,0x03,0x89,0x6b,0x18,0x49,0x39,0xad,0xa8,0x02,0x00,0x00,0x75,0x07,0x49,0x89,0x9d,0xa8,
        0x02,0x00,0x00};
    uint8_t *f = g_exe + g_build->rva_tex, *a = f + TL_ENTRY;
    int ok = 0;   /* encrypted on disk (SteamStub), see setup_worldmap */
    for (int t = 0; t < 1200 && !ok; t++) {
        MEMORY_BASIC_INFORMATION mi;
        ok = VirtualQuery(f, &mi, sizeof mi) && (mi.Protect & (PAGE_EXECUTE_READ | PAGE_EXECUTE_READWRITE | PAGE_EXECUTE_WRITECOPY)) &&
             !memcmp(f, ex_head, sizeof ex_head) && !memcmp(a, ex_app, sizeof ex_app);
        if (!ok) Sleep(50);
    }
    if (!ok) { status("Startup fix NOT active: target bytes do not match (after 60 s)"); return 0; }
    Sleep(500);
    g_tl_resume = a + TL_LEN;
    void *unused;
    /* the function hook first: without it, the stub falls back to the original (slow) way */
    MH_STATUS s = MH_CreateHook(f, (void *)h_tex, (void **)&o_tex);
    if (s == MH_OK) s = MH_CreateHook(a, (void *)tl_stub, &unused);
    if (s == MH_OK) s = MH_EnableHook(f);
    if (s == MH_OK) s = MH_EnableHook(a);
    if (s != MH_OK) { status("Startup fix NOT active: %s", MH_StatusToString(s)); return 0; }
    status("Startup fix ACTIVE (AOW4+%#x%s)", g_build->rva_tex, g_texverify ? ", VERIFY mode" : "");
    return 1;
}
/* ---- 7. Pool search fix: setup ---- */
void *g_vp_resume;                 /* used by fix-stubs.S */
extern void vp_skip(void);
static int g_poolsearch = 1;
static int setup_poolsearch(void) {
    static const uint8_t ex_head[] = {0x48,0x89,0x5c,0x24,0x08,0x4c,0x89,0x44,0x24,0x18,0x89,0x54,0x24,0x10,0x55,0x56,0x57,0x41,
        0x54,0x41,0x55,0x41,0x56,0x41,0x57,0x48,0x81,0xec,0x90,0x00,0x00,0x00,0x41,0xc7,0x00,0xff,0xff,0xff,0xff,0x8b,0xda,0x4c,0x8b,0xe9};
    static const uint8_t ex_loop[] = {   /* +0x14e: test of one free range, jumps to +0x2e1 if a slot is used */
        0x46,0x8d,0x34,0x16,0x41,0x03,0xde,0x8d,0x6b,0xff,0x41,0x3b,0xef,0x0f,0x83,0xcd,0x01,0x00,0x00,0x41,0x8b,0xc6,0x44,0x3b,
        0xf5,0x77,0x33,0x0f,0x1f,0x80,0x00,0x00,0x00,0x00,0x8b,0xc8,0x83,0xe1,0x3f,0x44,0x0f,0xb6,0xc1,0x8b,0xc8,0x85,0xc0,0x79,
        0x03,0x8d,0x48,0x3f,0xc1,0xf9,0x06,0x48,0x63,0xc9,0x49,0x8b,0x14,0xcb,0x4c,0x0f,0xa3,0xc2,0x0f,0x82,0x4b,0x01,0x00,0x00};
    static const uint8_t ex_next[] = {   /* +0x2e1: next slot (replaced up to +0x2ef), next word, next group */
        0x8b,0x9c,0x24,0xd8,0x00,0x00,0x00,0x41,0x8b,0xc2,0x49,0x0f,0xb3,0xc1,0x4d,0x85,0xc9,0x0f,0x85,0x38,0xfe,0xff,0xff};
    uint8_t *f = g_exe + g_build->rva_pool, *a = f + 0x2e1;
    int ok = 0;   /* encrypted on disk (SteamStub), see setup_worldmap */
    for (int t = 0; t < 1200 && !ok; t++) {
        MEMORY_BASIC_INFORMATION mi;
        ok = VirtualQuery(f, &mi, sizeof mi) && (mi.Protect & (PAGE_EXECUTE_READ | PAGE_EXECUTE_READWRITE | PAGE_EXECUTE_WRITECOPY)) &&
             !memcmp(f, ex_head, sizeof ex_head) && !memcmp(f + 0x14e, ex_loop, sizeof ex_loop) && !memcmp(a, ex_next, sizeof ex_next);
        if (!ok) Sleep(50);
    }
    if (!ok) { status("Pool search fix NOT active: target bytes do not match (after 60 s)"); return 0; }
    g_vp_resume = a + 14;
    void *unused;
    MH_STATUS s = MH_CreateHook(a, (void *)vp_skip, &unused);
    if (s == MH_OK) s = MH_EnableHook(a);
    if (s != MH_OK) { status("Pool search fix NOT active: %s", MH_StatusToString(s)); return 0; }
    status("Pool search fix ACTIVE (AOW4+%#x)", g_build->rva_pool);
    return 1;
}
static int setup_worldmap(void) {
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
    int ft = g_fasttext && setup_fasttext();
    find_build();
    int tl = g_build && g_texlist && setup_texlist();
    int vp = g_build && g_poolsearch && setup_poolsearch();
    int vf = g_prefilter && setup_prefilter();
    int wk = g_build && g_keepalive && setup_worldmap();
    if (!xi && !vf && !wk && !tl && !ft && !vp) { status("No part active"); goto done; }
    /* summary after 2 and 5 minutes, then every 5 minutes (counters are approximate: no lock, updates from several threads possible) */
    for (int m = 2, step = 2; ; step = m == 2 ? 3 : 5, m += step) {
        Sleep(step * 60000);
        uint64_t xc = g_xi_calls, xs = g_xi_saved, vc = g_vf_calls, vs = g_vf_skip;
        status("Summary after %d min: XInput %llu calls, %llu throttled (%.1f %%); prefilter %llu calls, %llu skipped "
               "(%.1f %%); world map %d armies kept", m, (unsigned long long)xc, (unsigned long long)xs,
               xc ? 100.0 * xs / xc : 0.0, (unsigned long long)vc, (unsigned long long)vs, vc ? 100.0 * vs / vc : 0.0, g_kn);
        if (tl) status("  startup fix: %llu textures appended in %llu calls (at most %llu per call), %llu million list steps saved, "
                       "%llu without slot%s", (unsigned long long)g_tl_n, (unsigned long long)g_tl_calls,
                       (unsigned long long)g_tl_max, (unsigned long long)(g_tl_steps / 1000000), (unsigned long long)g_tl_slow,
                       g_tl_bad ? "; LIST CHECK FAILED" : "");
        if (tl && g_texverify) status("  startup fix VERIFY: %llu calls checked, %llu inconsistent",
                                      (unsigned long long)g_tl_checked, (unsigned long long)g_tl_bad);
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
    g_texlist = ov("TEXTURE_LIST", 1) != 0;
    g_texverify = ov("TEXTURE_LIST_VERIFY", 0) != 0;
    g_fasttext = ov("FAST_TEXT", 1) != 0;
    g_poolsearch = ov("POOL_SEARCH", 1) != 0;
    g_dc_tid = GetCurrentThreadId();   /* DllMain runs on the game's main thread, which also runs the UI */
    g_st = open_here(L"AgeOfPerformance-status.txt", L"w");
    status("Age of Performance fix DLL v" AOP_VERSION " loaded (world map fix %s, XInput throttle %s, binding prefilter %s, "
           "startup fix %s, fast text %s, pool search fix %s)", g_keepalive ? "on" : "OFF", g_xithrottle ? "on" : "OFF", g_prefilter ? "on" : "OFF",
           g_texlist ? "on" : "OFF", g_fasttext ? "on" : "OFF", g_poolsearch ? "on" : "OFF");
    if (!g_keepalive && !g_xithrottle && !g_prefilter && !g_texlist && !g_fasttext && !g_poolsearch) { if (g_st) fclose(g_st); g_st = NULL; return TRUE; }
    CloseHandle(CreateThread(NULL, 0, worker, NULL, 0, NULL));
    return TRUE;
}
