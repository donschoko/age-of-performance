/* AoW4-Mess-DLL (Plan 6.1), 23.11.2026. v11: UI-Sonde (Noesis-Datenbindung, siehe unten). v4: zusätzlich Schalter-Abfragen protokollieren und per aow4hook.ini überschreiben.
 * Proxy für version.dll. Laden über die Startoption WINEDLLOVERRIDES="version=n,b".
 * Abschalten: Startoption entfernen oder AOW4HOOK=0 setzen.
 *
 * Ablauf: Ein Hintergrundthread wartet, bis SteamStub den Code entschlüsselt hat (Zielbytes stimmen mit dem
 * Speicherabzug vom 23.11. überein). Er setzt die Hooks erst dann und nur, wenn Build-Kennung und alle Zielbytes passen.
 * Sonst bleibt das Spiel unverändert, und im Log steht der Grund.
 * Ausgabe: messungen/hook/<Startzeit>/{log.txt, rec.bin, cnt.bin, cal.txt}
 *   rec.bin: je 32 Byte {u64 tsc, u64 this, u64 ret, u64 (tid<<8)|id}
 *   cnt.bin: je 16 Byte {u64 tsc, u64 Zählerstand Ziel 1}, alle ~2 ms
 *   cal.txt: "tsc unix_ns" einmal pro Sekunde (rdtsc -> Wanduhr, für MangoHud/perf)
 *   schalter.txt (v4): jede abgefragte Engine-Einstellung einmal (Name, Typ, gefunden, Wert, ggf. Override)
 *   Arbeitsordner W = %AOP_MEASURE_DIR% (Windows-Pfad, z. B. Z:\home\<user>\age-of-performance\tools) oder der Ordner der DLL.
 *   Ausgabe unter W\messungen\hook\<Startzeit>. Überschreiben: W\aow4hook.ini, Zeilen NAME=Wert (# = Kommentar). Sonderschalter: SNAPSHOTS=1
 *   views.bin (v5): je 32 Byte {u64 tsc, u64 viewer, u64 view, u32 vftable-RVA, u8 Art (0 Bestand, 1 neu, 2 weg), u8 +0x158, u8 +0x159, u8}
 *   snap.bin (v2): je 32800 Byte {u64 tsc, u64 rsp, u64 len, u64 tid, 32 KB Stack ab rsp}, Ziel 0, nur Hauptthread, max. einer pro 2 ms (v3) */
#include <windows.h>
#include <stdio.h>
#include <stdint.h>
#include <intrin.h>
#include "MinHook.h"

#define RING (1u << 20)
typedef struct { uint64_t tsc, self, ret, idtid; } rec_t;

/* von stubs.S benutzt */
rec_t g_ring[RING];
volatile int64_t g_pos;
volatile uint64_t g_count[16];
void *g_tramp[16];
void *g_real[14];
#define SNAP 1024
typedef struct { uint64_t tsc, rsp, len, tid; uint8_t stack[32768]; } snap_t;
uint64_t g_last_snap;
snap_t g_snap[SNAP];
volatile int64_t g_spos;
uint64_t g_main_tid;

extern char stub_rec0[], stub_cnt1[], stub_cnt2[], stub_rec3[], stub_rec4[], stub_rec8[], stub_rec9[];
uint64_t g_last_snap9;
volatile uint64_t g_viewer;
static uint8_t h_geti(const char *n, int32_t *v);
static uint8_t h_getf(const char *n, float *v);
static uint8_t h_getb(const char *n, uint8_t *v);
static void h_stackmodel(char *stack);
static void h_destroymodel(char *stack);
#define NT 12

#define IMAGE_BASE 0x140000000ull
#define BUILD_TIMESTAMP 0x6afc4f9bu   /* AOW4.exe vom 19.11.2026, v1.17004.127390 */

static const struct {
    uint32_t rva; const char *name; void *stub; uint8_t expect[16];
} targets[NT] = {
    {0x8d0900, "TGCAnimationSourceE::vf36", stub_rec0,
     {0x48,0x89,0x5c,0x24,0x08,0x48,0x89,0x6c,0x24,0x10,0x48,0x89,0x74,0x24,0x18,0x48}},
    {0x89f7c0, "REModelFrameSet (heissester Block)", stub_cnt1,
     {0x85,0xd2,0x0f,0x88,0x22,0x03,0x00,0x00,0x48,0x8b,0xc4,0x56,0x41,0x54,0x41,0x55}},
    {0x8c3a20, "TGCAModelAnimationQuery/TGCACachedQuery::vf16 (nur gezaehlt)", stub_cnt2,
     {0x48,0x89,0x5c,0x24,0x08,0x48,0x89,0x6c,0x24,0x18,0x48,0x89,0x74,0x24,0x20,0x57}},
    {0x90d190, "TGCAFeatherControllerE::vf36", stub_rec3,
     {0x48,0x89,0x5c,0x24,0x20,0x48,0x89,0x54,0x24,0x10,0x48,0x89,0x4c,0x24,0x08,0x55}},
    {0x80f250, "GCMViewDefinition-Invalidierung", stub_rec4,
     {0x48,0x89,0x5c,0x24,0x08,0x48,0x89,0x6c,0x24,0x10,0x48,0x89,0x74,0x24,0x18,0x48}},
    {0x6083c0, "Schalter int", (void *)h_geti,
     {0x48,0x83,0xec,0x28,0x48,0x8b,0xc1,0x48,0x8b,0x0d,0x92,0x99,0x03,0x02,0x48,0x85}},
    {0x608400, "Schalter float", (void *)h_getf,
     {0x48,0x83,0xec,0x28,0x48,0x8b,0xc1,0x48,0x8b,0x0d,0x52,0x99,0x03,0x02,0x48,0x85}},
    {0x608480, "Schalter bool", (void *)h_getb,
     {0x48,0x83,0xec,0x28,0x48,0x8b,0xc1,0x48,0x8b,0x0d,0xd2,0x98,0x03,0x02,0x48,0x85}},
    {0x809720, "GCMViewer-Update (v5)", stub_rec8,
     {0x48,0x8b,0xc4,0x48,0x89,0x50,0x10,0x48,0x89,0x48,0x08,0x55,0x53,0x56,0x57,0x41}},
    {0x7e7370, "TGCMViewer::DestroyView (v6, mit Stack)", stub_rec9,
     {0x48,0x85,0xd2,0x0f,0x84,0xe7,0x00,0x00,0x00,0x48,0x89,0x5c,0x24,0x08,0x48,0x89}},
    {0xe591e0, "TStackE::UpdateModelPresence (v7, Keep-Alive)", (void *)h_stackmodel,
     {0x48,0x89,0x5c,0x24,0x08,0x48,0x89,0x6c,0x24,0x10,0x48,0x89,0x74,0x24,0x18,0x57}},
    {0xe24a20, "TStackE::DestroyModel (v9, Sonde)", (void *)h_destroymodel,
     {0x48,0x89,0x5c,0x24,0x08,0x57,0x48,0x83,0xec,0x20,0x48,0x83,0xb9,0x78,0x03,0x00}},
};

/* ---- v7: Keep-Alive für Armee-Modelle ----
 * 0x140e591e0(stack) entscheidet, ob eine Armee (TStackE) ein Modell haben soll, und baut es dann auf (0x140e13820) oder ab
 * (0x140e24a20 -> DestroyView). Zustand [[stack+0x100]+0x64]: 2 = im Bild, 1 = Randbereich (vorhandenes Modell bleibt, neues nur
 * bei freiem Budget), 0 = außerhalb. Beim Schwenken fällt der Zustand auf 0 und das Modell wird zerstört; kommt die Kamera zurück,
 * wird es mit ~100 ms auf dem Hauptthread neu gebaut. Keep-Alive: Hat die Armee ein Modell ([stack+0x378]) und ist der Zustand 0,
 * wird die Entscheidung übersprungen. Sobald die Armee wieder in Randbereich/Bild kommt, läuft die Originallogik (inkl. Nebel-
 * und Spielerprüfung) normal, ein dann nötiger Abbau passiert also nur verspätet. Tod/Entfernen einer Armee laufen über andere
 * Pfade (TStackE::vf22 u. a.) und sind nicht betroffen. Einschalten: KEEPALIVE=1 in aow4hook.ini. */
static int g_keepalive;            /* 0 aus, sonst an */
static double g_keep_s = -1;      /* KEEPALIVE_S: wie lange ein Modell außerhalb behalten wird (s), <0 = unbegrenzt */
static int g_keep_max = 256;       /* KEEPALIVE_MAX: höchstens so viele Armeen gleichzeitig behalten */
/* v8: zeitlich begrenzt. v7 (unbegrenzt) senkte die Spitzen von 14 auf 3, kostete aber +33 % Bildzeit, weil behaltene
 * Armeen außerhalb des Bildes voll weiteranimiert werden (REModelFrameSet-Zugriffe ~9x). */
/* v10: Behaltene Armeen werden eingefroren. Die Armee-View V = [[stack+0x378]+0xe0] (Sonde v9) hat Einträge [V+0x148]
 * (Anzahl [V+0x150]); ein Eintrag I wird in der Viewer-Schleife (0x1408099c4) nur animiert, wenn I+0x1e1 (Aktivierung, sonst
 * nur beim Aufbau in GCMObject.cpp gesetzt) ungleich 0 ist. Einfrieren = I+0x1e1 auf 0, Auftauen = Originalwert zurück, aber nur
 * nach Prüfung, dass Modell, View und Eintrag noch dieselben sind. Lesen/Schreiben über Read/WriteProcessMemory (kein Absturz
 * bei ungültigen Zeigern). Schalter FREEZE=1 (Standard an). */
#define KH 1024
#define KI 8
typedef struct { char *stack; uint64_t t0, M, V; int ni; uint64_t it[KI]; uint8_t o1e1[KI]; } kent_t;
static kent_t g_kh[KH];
static int g_kn, g_freeze = 1;
static SRWLOCK g_klock = SRWLOCK_INIT;
static uint64_t g_tsc_hz;
static int rdm(uint64_t a, void *d, size_t n) { SIZE_T g = 0; return a && ReadProcessMemory(GetCurrentProcess(), (void *)a, d, n, &g) && g == n; }
static int wrm(uint64_t a, const void *d, size_t n) { SIZE_T g = 0; return a && WriteProcessMemory(GetCurrentProcess(), (void *)a, d, n, &g) && g == n; }
static int kfind(char *st) {
    unsigned h = (unsigned)(((uintptr_t)st >> 4) * 2654435761u) & (KH - 1);
    for (int i = 0; i < KH; i++, h = (h + 1) & (KH - 1)) {
        if (g_kh[h].stack == st) return h;
        if (!g_kh[h].stack) return -1 - h;
    }
    return -1 - KH;  /* voll */
}
static void kdel(int h) {  /* Löschen mit Nachrücken (lineares Sondieren) */
    g_kh[h].stack = NULL; g_kn--;
    for (int j = (h + 1) & (KH - 1); g_kh[j].stack; j = (j + 1) & (KH - 1)) {
        kent_t e = g_kh[j]; g_kh[j].stack = NULL; g_kn--;
        int f = kfind(e.stack); g_kh[-1 - f] = e; g_kn++;
    }
}
static void kfreeze(kent_t *e) {
    e->ni = 0; e->M = *(uint64_t *)(e->stack + 0x378); e->V = 0;
    uint64_t items = 0; int32_t n = 0;
    if (!rdm(e->M + 0xe0, &e->V, 8) || !rdm(e->V + 0x148, &items, 8) || !rdm(e->V + 0x150, &n, 4) || n <= 0) return;
    for (int j = 0; j < n && e->ni < KI; j++) {
        uint64_t I = 0; uint8_t o = 0, z = 0;
        if (!rdm(items + 8 * j, &I, 8) || !I || !rdm(I + 0x1e1, &o, 1)) continue;
        e->it[e->ni] = I; e->o1e1[e->ni] = o; e->ni++;
        if (g_freeze && o && wrm(I + 0x1e1, &z, 1)) g_count[13]++;
    }
}
static void kthaw(kent_t *e) {  /* nur wenn Modell, View und Einträge unverändert */
    uint64_t M = 0, V = 0, items = 0; int32_t n = 0;
    if (!e->ni || !rdm((uint64_t)(uintptr_t)e->stack + 0x378, &M, 8) || M != e->M || !rdm(M + 0xe0, &V, 8) || V != e->V) return;
    if (!rdm(V + 0x148, &items, 8) || !rdm(V + 0x150, &n, 4) || n <= 0 || n > 64) return;
    uint64_t cur[64]; if (!rdm(items, cur, (size_t)n * 8)) return;
    for (int k = 0; k < e->ni; k++) {
        int ok = 0; for (int j = 0; j < n; j++) if (cur[j] == e->it[k]) ok = 1;
        if (ok && g_freeze && e->o1e1[k] && wrm(e->it[k] + 0x1e1, &e->o1e1[k], 1)) g_count[14]++;
    }
}
static void h_stackmodel(char *stack) {
    g_count[11]++;
    if (g_keepalive && stack) {
        int has = *(void **)(stack + 0x378) != NULL;
        char *cell = *(char **)(stack + 0x100);
        int out = cell && *(int32_t *)(cell + 0x64) == 0;
        AcquireSRWLockExclusive(&g_klock);
        int f = kfind(stack);
        if (has && out) {
            uint64_t now = __rdtsc();
            if (f >= 0) {
                if (g_keep_s < 0 || (double)(now - g_kh[f].t0) < g_keep_s * g_tsc_hz) {
                    ReleaseSRWLockExclusive(&g_klock); g_count[10]++; return;   /* behalten (bleibt eingefroren) */
                }
                kthaw(&g_kh[f]); kdel(f); g_count[12]++;                         /* Zeit abgelaufen -> abbauen */
            } else if (f > -1 - KH && g_kn < g_keep_max) {
                kent_t *e = &g_kh[-1 - f]; memset(e, 0, sizeof *e); e->stack = stack; e->t0 = now; g_kn++;
                kfreeze(e);
                ReleaseSRWLockExclusive(&g_klock); g_count[10]++; return;       /* neu behalten + einfrieren */
            }
        } else if (f >= 0) {
            kthaw(&g_kh[f]); kdel(f);                                            /* wieder im Bild/Rand -> auftauen */
        }
        ReleaseSRWLockExclusive(&g_klock);
    }
    ((void (*)(char *))g_tramp[10])(stack);
}
static void kforget(char *stack) {  /* Modell wird abgebaut (z. B. Tod, Umbau): Eintrag verwerfen, nichts zurückschreiben */
    AcquireSRWLockExclusive(&g_klock);
    int f = kfind(stack); if (f >= 0) { kdel(f); g_count[15]++; }
    ReleaseSRWLockExclusive(&g_klock);
}

/* ---- Schalter: protokollieren und überschreiben ---- */
typedef uint8_t (*get_t)(const char *, void *);
#define MAXSW 512
static struct { char name[64]; char type; uint8_t found; double val; uint64_t calls; } g_sw[MAXSW];
static int g_nsw;
static struct { char name[64]; double val; } g_ov[64];
static int g_nov;
static SRWLOCK g_swlock = SRWLOCK_INIT;
static FILE *g_swf;
static int find_ov(const char *n) {
    for (int i = 0; i < g_nov; i++) if (!strcmp(g_ov[i].name, n)) return i;
    return -1;
}
static void note(const char *n, char type, uint8_t found, double val, int ov) {
    AcquireSRWLockExclusive(&g_swlock);
    int i;
    for (i = 0; i < g_nsw; i++) if (!strcmp(g_sw[i].name, n)) break;
    if (i == g_nsw && g_nsw < MAXSW) {
        g_nsw++;
        snprintf(g_sw[i].name, 64, "%s", n); g_sw[i].type = type; g_sw[i].found = found; g_sw[i].val = val;
        if (g_swf) {
            SYSTEMTIME st; GetLocalTime(&st);
            fprintf(g_swf, "%02d:%02d:%02d %c %-40s gefunden=%d Wert=%g%s\n", st.wHour, st.wMinute, st.wSecond,
                    type, n, found, val, ov >= 0 ? "  (UEBERSCHRIEBEN)" : "");
            fflush(g_swf);
        }
    }
    if (i < MAXSW) g_sw[i].calls++;
    ReleaseSRWLockExclusive(&g_swlock);
}
static uint8_t h_geti(const char *n, int32_t *v) {
    uint8_t r = ((get_t)g_tramp[5])(n, v);
    int o = find_ov(n);
    if (o >= 0) { *v = (int32_t)g_ov[o].val; r = 1; }
    note(n, 'i', r, *v, o);
    return r;
}
static uint8_t h_getf(const char *n, float *v) {
    uint8_t r = ((get_t)g_tramp[6])(n, v);
    int o = find_ov(n);
    if (o >= 0) { *v = (float)g_ov[o].val; r = 1; }
    note(n, 'f', r, *v, o);
    return r;
}
static uint8_t h_getb(const char *n, uint8_t *v) {
    uint8_t r = ((get_t)g_tramp[7])(n, v);
    int o = find_ov(n);
    if (o >= 0) { *v = g_ov[o].val != 0; r = 1; }
    note(n, 'b', r, *v, o);
    return r;
}
static char g_work[MAX_PATH];   /* Arbeitsordner: %AOP_MEASURE_DIR% oder Ordner der DLL (ohne Backslash am Ende) */
static void read_ini(void) {
    char fn[MAX_PATH + 16]; snprintf(fn, sizeof fn, "%s\\aow4hook.ini", g_work);
    FILE *f = fopen(fn, "r");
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

static const char *real_names[14] = {
    "GetFileVersionInfoA", "GetFileVersionInfoExA", "GetFileVersionInfoExW", "GetFileVersionInfoSizeA",
    "GetFileVersionInfoSizeExA", "GetFileVersionInfoSizeExW", "GetFileVersionInfoSizeW", "GetFileVersionInfoW",
    "VerFindFileA", "VerFindFileW", "VerInstallFileA", "VerInstallFileW", "VerQueryValueA", "VerQueryValueW"};

static FILE *g_log;
static char g_dir[MAX_PATH];

static void logf_(const char *fmt, ...) {
    if (!g_log) return;
    SYSTEMTIME st; GetLocalTime(&st);
    fprintf(g_log, "%02d:%02d:%02d.%03d ", st.wHour, st.wMinute, st.wSecond, st.wMilliseconds);
    va_list ap; va_start(ap, fmt); vfprintf(g_log, fmt, ap); va_end(ap);
    fputc('\n', g_log); fflush(g_log);
}

static uint64_t unix_ns(void) {
    FILETIME ft; GetSystemTimePreciseAsFileTime(&ft);
    uint64_t t = ((uint64_t)ft.dwHighDateTime << 32) | ft.dwLowDateTime;
    return (t - 116444736000000000ull) * 100;
}

static DWORD prot(int i) {
    MEMORY_BASIC_INFORMATION mi;
    if (!VirtualQuery((void *)(IMAGE_BASE + targets[i].rva), &mi, sizeof mi)) return 0;
    return mi.Protect;
}
static BOOL is_exec(int i) {
    return (prot(i) & (PAGE_EXECUTE | PAGE_EXECUTE_READ | PAGE_EXECUTE_READWRITE | PAGE_EXECUTE_WRITECOPY)) != 0;
}
static BOOL bytes_ok(int i) {
    const uint8_t *p = (const uint8_t *)(IMAGE_BASE + targets[i].rva);
    return memcmp(p, targets[i].expect, 16) == 0;
}

/* ---- v5: Lebenszyklus der Views ---- */
typedef struct { uint64_t tsc, viewer, view; uint32_t vt_rva; uint8_t kind, f158, f159, pad; } vev_t;
static uint64_t *g_prev, *g_cur; static int g_nprev;
static int cmpu64(const void *a, const void *b) { uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b; return x < y ? -1 : x > y; }
static int rd(uint64_t addr, void *dst, size_t n) {
    SIZE_T got = 0; return ReadProcessMemory(GetCurrentProcess(), (void *)addr, dst, n, &got) && got == n;
}
static void view_event(FILE *f, uint64_t viewer, uint64_t v, uint8_t kind) {
    vev_t e = {__rdtsc(), viewer, v, 0, kind, 0, 0, 0}; uint64_t vt = 0; uint8_t fl[2] = {0, 0};
    if (rd(v, &vt, 8) && vt >= IMAGE_BASE && vt < IMAGE_BASE + 0x3000000) e.vt_rva = (uint32_t)(vt - IMAGE_BASE);
    if (rd(v + 0x158, fl, 2)) { e.f158 = fl[0]; e.f159 = fl[1]; }
    fwrite(&e, sizeof e, 1, f);
}
static uint64_t g_main_viewer; static int g_view_polls;
static void poll_views(FILE *f) {
    uint64_t viewer = g_viewer; if (!viewer) return;
    uint64_t arr = 0; int32_t n = 0;
    if (!rd(viewer + 0x90, &arr, 8) || !rd(viewer + 0x98, &n, 4) || n <= 0 || n > 200000) return;
    /* mehrere Viewer möglich (Welt, Frontend-Porträts): nur den mit den meisten Views verfolgen */
    if (viewer != g_main_viewer) { if (n < g_nprev / 2 || n < 100) return; g_main_viewer = viewer; g_nprev = 0; }
    static int cap = 0;
    if (n > cap) { cap = n * 2; g_prev = realloc(g_prev, cap * 8); g_cur = realloc(g_cur, cap * 8); }
    if (!rd(arr, g_cur, (size_t)n * 8)) return;
    qsort(g_cur, n, 8, cmpu64);
    if (g_view_polls++ == 0) {  /* Erstbestand */
        for (int i = 0; i < n; i++) view_event(f, viewer, g_cur[i], 0);
    } else {
        int i = 0, j = 0;
        while (i < g_nprev || j < n) {
            if (j >= n || (i < g_nprev && g_prev[i] < g_cur[j])) { view_event(f, viewer, g_prev[i], 2); i++; }
            else if (i >= g_nprev || g_cur[j] < g_prev[i]) { view_event(f, viewer, g_cur[j], 1); j++; }
            else { i++; j++; }
        }
    }
    uint64_t *t = g_prev; g_prev = g_cur; g_cur = t; g_nprev = n;
}

/* ---- v9: Sonde Armee -> Modell -> View ----
 * Beim Abbau eines Armee-Modells (0x140e24a20, Hauptthread) wird das Modell M=[stack+0x378] bis zu 4 Zeigerstufen tief nach
 * Zeigern auf Views der Viewer-Liste durchsucht (Pfad = Offsets). Nach dem Abbau wird geprüft, welche dieser Views wirklich
 * verschwunden oder zum Abbau markiert sind (+0x158 Bit 0). Höchstens PROBE_MAX Abbauten, Ausgabe sonde.txt. */
static FILE *g_probef; static int g_probes, g_probe_max = 0;
static uint64_t *g_vs; static int g_nvs;
static int vs_has(uint64_t q) {
    int lo = 0, hi = g_nvs - 1;
    while (lo <= hi) { int m = (lo + hi) / 2; if (g_vs[m] == q) return 1; if (g_vs[m] < q) lo = m + 1; else hi = m - 1; }
    return 0;
}
static int load_views(void) {
    uint64_t viewer = g_main_viewer ? g_main_viewer : g_viewer, arr = 0; int32_t n = 0;
    if (!viewer || !rd(viewer + 0x90, &arr, 8) || !rd(viewer + 0x98, &n, 4) || n <= 0 || n > 200000) return 0;
    g_vs = realloc(g_vs, (size_t)n * 8);
    if (!rd(arr, g_vs, (size_t)n * 8)) return 0;
    qsort(g_vs, n, 8, cmpu64); g_nvs = n; return n;
}
#define PMAXF 64
static struct { uint64_t v; int depth; uint32_t off[5]; } g_found[PMAXF]; static int g_nfound, g_nodes;
static void probe_scan(uint64_t obj, int depth, uint32_t *path, int maxd) {
    static uint8_t bufs[5][0x1000];
    if (g_nodes++ > 6000 || g_nfound >= PMAXF) return;
    size_t len = depth == 0 ? 0x1000 : (depth == 1 ? 0x400 : 0x200);
    uint8_t *b = bufs[depth];
    if (!rd(obj, b, len)) { len = 0x100; if (!rd(obj, b, len)) return; }
    for (size_t o = 0; o < len; o += 8) {
        uint64_t q = *(uint64_t *)(b + o); path[depth] = (uint32_t)o;
        if (q < 0x10000 || q >= 0x7fff00000000ull || (q & 7)) continue;
        if (vs_has(q)) {
            int dup = 0; for (int i = 0; i < g_nfound; i++) if (g_found[i].v == q && g_found[i].depth <= depth) dup = 1;
            if (!dup && g_nfound < PMAXF) { g_found[g_nfound].v = q; g_found[g_nfound].depth = depth;
                memcpy(g_found[g_nfound].off, path, sizeof(uint32_t) * 5); g_nfound++; }
        } else if (depth + 1 < maxd && (q < IMAGE_BASE || q >= IMAGE_BASE + 0x3000000)) {
            probe_scan(q, depth + 1, path, maxd);
        }
    }
}
static void h_destroymodel(char *stack) {
    void (*orig)(char *) = (void (*)(char *))g_tramp[11];
    if (stack) kforget(stack);
    uint64_t M = stack ? *(uint64_t *)(stack + 0x378) : 0;
    if (!g_probef || g_probes >= g_probe_max || !M || !load_views()) { orig(stack); return; }
    int id = ++g_probes; uint64_t t0 = __rdtsc();
    uint32_t path[5] = {0}; g_nfound = 0; g_nodes = 0;
    probe_scan(M, 0, path, 4);
    uint64_t t1 = __rdtsc();
    fprintf(g_probef, "Sonde %d: stack=%#llx M=%#llx, %d Views in Liste, %d Knoten gelesen, %.1f ms, %d Treffer\n", id,
            (unsigned long long)(uintptr_t)stack, (unsigned long long)M, g_nvs, g_nodes, (t1 - t0) / (g_tsc_hz / 1e3), g_nfound);
    orig(stack);
    load_views();
    for (int i = 0; i < g_nfound; i++) {
        uint64_t v = g_found[i].v; uint8_t fl = 0; int32_t ni = -1; rd(v + 0x158, &fl, 1); rd(v + 0x150, &ni, 4);
        int still = vs_has(v);
        fprintf(g_probef, "   V=%#llx Tiefe %d Pfad M", (unsigned long long)v, g_found[i].depth);
        for (int d = 0; d <= g_found[i].depth; d++) fprintf(g_probef, "%s+%#x", d ? " -> " : "", g_found[i].off[d]);
        fprintf(g_probef, "   nach Abbau: %s, +0x158=%#x, Einträge %d\n", still ? (fl & 1 ? "markiert" : "noch da") : "WEG", fl, ni);
        if (ni > 0 && ni < 64) {
            uint64_t items = 0; rd(v + 0x148, &items, 8);
            for (int j = 0; j < ni && j < 6; j++) {
                uint64_t it = 0, a = 0; uint8_t f = 0; rd(items + 8 * j, &it, 8);
                if (it) { rd(it + 0x18, &a, 8); rd(it + 0x1e2, &f, 1); }
                fprintf(g_probef, "      Eintrag %d: %#llx, +0x18=%#llx, +0x1e2=%d\n", j, (unsigned long long)it, (unsigned long long)a, f);
            }
        }
    }
    fflush(g_probef);
}

/* ---- v11: UI-Sonde (Plan 1c, H6) ----
 * Noesis.dll (UI-Bibliothek, unverschlüsselt, Exporte mit Namen, Build 10.10.2024). Drei Hooks, ausgewertet nur auf dem
 * Hauptthread (= UI-Thread; andere Threads werden nur gezählt):
 *  N0 BindingExpression::OnNotifyPropertyChanged(this, sender, args), RVA 0x43350. Wird für JEDE Bindung aufgerufen, die am
 *     Absender hängt, auch wenn die gemeldete Eigenschaft gar nicht gebunden ist (die Funktion prüft das selbst: Pfadeinträge
 *     [this+0x50], Anzahl [this+0x58], je 0x30 Byte). Schlüssel A = (vtable des Absenders, Symbol der Eigenschaft = args+0).
 *  N1 RVA 0x42e00 (nicht exportiert, wird von N0 bei Treffer gerufen): Ziel der Bindung sofort neu setzen.
 *     Ziel-Objekt [this+0x18], Ziel-DependencyProperty [this+0x20] (Name: Symbol [dp+0x10]). Schlüssel U = (vtable Ziel, dp).
 *  N2 DependencyObject::NotifyPropertyChanged(this, dp, stored, alt, neu, bool geändert, bool, metadata), RVA 0x1b760:
 *     merkt, ob die Neuberechnung in N1 den Zielwert wirklich geändert hat.
 * Zeiten per rdtsc um den Originalaufruf (inklusive allem, was darin passiert, also auch Getter im Spielcode, Konverter,
 * DataTrigger). "oben" = nicht in einem anderen N0/N1 verschachtelt (Summe ohne Doppelzählung).
 * Ausgabe: ui.csv (jede Sekunde die Zuwächse) und ui-keys.txt (Namen + Aufrufketten, alle 10 s neu geschrieben).
 * Einschalten: UIPROBE=1 in aow4hook.ini. */
#define NOESIS_TS 0x6707ea85u
#define UK 16384           /* max. Schlüssel A bzw. U */
#define UH 32768           /* Hashtabelle (Zweierpotenz) */
#define NCAL 2             /* Aufrufketten-Stichproben pro Schlüssel A */
#define NFR 12
typedef struct { uint64_t vt; uint32_t sym, ncal; uint64_t calls, notif, upd, chg, ttop, tincl; uint64_t cal[NCAL][NFR]; } akey_t;
typedef struct { uint64_t vt, dp; uint64_t upd, chg, ttop, tincl; } ukey_t;
static akey_t g_ak[UK]; static int32_t g_ah[UH]; static volatile int g_akn;
static ukey_t g_uk[UK]; static int32_t g_uh[UH]; static volatile int g_ukn;
static volatile uint64_t g_ui_other_tid, g_ui_other, g_ui_full, g_bcalls, g_bchg, g_ui_deep;
static uint64_t g_ui_tid, g_nb, g_nsz, g_selfb, g_selfe;
static int g_uiprobe;
void *g_ntramp[3];
static struct { int kind, key; uint64_t target, dp; int changed; } g_cs[32]; static int g_csd;
static uint64_t g_last_sender, g_last_args; static uint32_t g_last_sym;
static const struct { const char *exp; uint32_t rva; uint8_t expect[16]; } ntargets[3] = {
    {"?OnNotifyPropertyChanged@BindingExpression@Noesis@@AEAAXPEAVBaseComponent@2@AEBUPropertyChangedEventArgs@2@@Z", 0x43350,
     {0x40,0x57,0x41,0x54,0x41,0x55,0x48,0x83,0xec,0x30,0xf6,0x41,0x79,0x40,0x4d,0x8b}},
    {NULL, 0x42e00,
     {0x48,0x89,0x5c,0x24,0x10,0x48,0x89,0x6c,0x24,0x18,0x48,0x89,0x74,0x24,0x20,0x57}},
    {"?NotifyPropertyChanged@DependencyObject@Noesis@@AEAAXPEBVDependencyProperty@2@PEAUStoredValue@2@PEBX2_N3PEBVPropertyMetadata@2@@Z", 0x1b760,
     {0x48,0x89,0x74,0x24,0x18,0x48,0x89,0x7c,0x24,0x20,0x41,0x54,0x41,0x55,0x41,0x56}},
};
static inline uint32_t hmix(uint64_t a, uint64_t b) {
    uint64_t x = a * 0x9E3779B97F4A7C15ull ^ (b + 0x632BE59BD9B4E019ull) * 0xC2B2AE3D27D4EB4Full;
    return (uint32_t)(x >> 37);
}
static int akey(uint64_t vt, uint32_t sym) {
    uint32_t h = hmix(vt, sym) & (UH - 1);
    for (int i = 0; i < 128; i++, h = (h + 1) & (UH - 1)) {
        int j = g_ah[h];
        if (j < 0) {
            if (g_akn >= UK) return -1;
            j = g_akn; g_ak[j].vt = vt; g_ak[j].sym = sym;
            __asm__ volatile("" ::: "memory");
            g_ah[h] = j; g_akn = j + 1; return j;
        }
        if (g_ak[j].vt == vt && g_ak[j].sym == sym) return j;
    }
    return -1;
}
static int ukey(uint64_t vt, uint64_t dp) {
    uint32_t h = hmix(vt, dp) & (UH - 1);
    for (int i = 0; i < 128; i++, h = (h + 1) & (UH - 1)) {
        int j = g_uh[h];
        if (j < 0) {
            if (g_ukn >= UK) return -1;
            j = g_ukn; g_uk[j].vt = vt; g_uk[j].dp = dp;
            __asm__ volatile("" ::: "memory");
            g_uh[h] = j; g_ukn = j + 1; return j;
        }
        if (g_uk[j].vt == vt && g_uk[j].dp == dp) return j;
    }
    return -1;
}
static inline int on_ui_thread(void) { return __readgsqword(0x48) == g_ui_tid; }
static inline int ptr_ok(uint64_t p) { return p >= 0x10000 && p < 0x7fffffff0000ull && !(p & 7); }

static uint64_t h_onpc(char *self, uint64_t *sender, const uint32_t *args) {
    uint64_t (*orig)(char *, uint64_t *, const uint32_t *) = g_ntramp[0];
    if (!on_ui_thread()) { g_ui_other++; if (!g_ui_other_tid) g_ui_other_tid = __readgsqword(0x48); return orig(self, sender, args); }
    if (g_csd >= 31) { g_ui_deep++; return orig(self, sender, args); }
    uint64_t vt = ptr_ok((uint64_t)(uintptr_t)sender) ? *sender : 0;
    uint32_t sym = args ? args[0] : 0xffffffffu;
    int k = akey(vt, sym);
    if (k < 0) { g_ui_full++; return orig(self, sender, args); }
    akey_t *e = &g_ak[k];
    e->calls++;
    if ((uint64_t)(uintptr_t)sender != g_last_sender || (uint64_t)(uintptr_t)args != g_last_args || sym != g_last_sym) e->notif++;
    if ((e->calls & 8191) == 1 && e->ncal < NCAL) {  /* Aufrufkette: wer im Spiel meldet die Änderung? */
        void *fr[NFR + 2]; uint64_t s[NFR] = {0};
        int n = RtlCaptureStackBackTrace(0, NFR + 2, fr, NULL), m = 0;
        for (int i = 0; i < n && m < NFR; i++) {
            uint64_t a = (uint64_t)(uintptr_t)fr[i];
            if (a >= g_selfb && a < g_selfe) continue;
            s[m++] = a;
        }
        int dup = 0;
        for (uint32_t j = 0; j < e->ncal; j++) if (!memcmp(e->cal[j], s, sizeof s)) dup = 1;
        if (!dup) { memcpy(e->cal[e->ncal], s, sizeof s); __asm__ volatile("" ::: "memory"); e->ncal++; }
    }
    int d = g_csd++; g_cs[d].kind = 1; g_cs[d].key = k;
    uint64_t t0 = __rdtsc();
    uint64_t r = orig(self, sender, args);
    uint64_t dt = __rdtsc() - t0;
    g_csd = d;
    g_last_sender = (uint64_t)(uintptr_t)sender; g_last_args = (uint64_t)(uintptr_t)args; g_last_sym = sym;
    e->tincl += dt; if (d == 0) e->ttop += dt;
    return r;
}
static uint64_t h_upd(char *self) {
    uint64_t (*orig)(char *) = g_ntramp[1];
    if (!on_ui_thread() || g_csd >= 31) return orig(self);
    uint64_t tgt = *(uint64_t *)(self + 0x18), dp = *(uint64_t *)(self + 0x20);
    uint64_t vt = ptr_ok(tgt) ? *(uint64_t *)(uintptr_t)tgt : 0;
    int k = ukey(vt, dp);
    if (k < 0) { g_ui_full++; return orig(self); }
    int outer = (g_csd > 0 && g_cs[g_csd - 1].kind == 1) ? g_cs[g_csd - 1].key : -1;
    int d = g_csd++; g_cs[d].kind = 2; g_cs[d].key = k; g_cs[d].target = tgt; g_cs[d].dp = dp; g_cs[d].changed = 0;
    uint64_t t0 = __rdtsc();
    uint64_t r = orig(self);
    uint64_t dt = __rdtsc() - t0;
    g_csd = d;
    int ch = g_cs[d].changed;
    ukey_t *u = &g_uk[k];
    u->upd++; u->tincl += dt; if (d == 0) u->ttop += dt; if (ch) u->chg++;
    if (outer >= 0) { g_ak[outer].upd++; if (ch) g_ak[outer].chg++; }
    return r;
}
static uint64_t h_donpc(char *self, uint64_t dp, void *stored, const void *o, const void *n, uint8_t changed, uint8_t isbc, void *meta) {
    uint64_t (*orig)(char *, uint64_t, void *, const void *, const void *, uint8_t, uint8_t, void *) = g_ntramp[2];
    if (on_ui_thread()) {
        g_bcalls++; if (changed) g_bchg++;
        if (g_csd > 0 && changed) {
            int d = g_csd - 1;
            if (g_cs[d].kind == 2 && g_cs[d].target == (uint64_t)(uintptr_t)self && g_cs[d].dp == dp) g_cs[d].changed = 1;
        }
    }
    return orig(self, dp, stored, o, n, changed, isbc, meta);
}

/* Namen (nur im Beobachter-Thread, Lesen über ReadProcessMemory) */
static struct { uint32_t rva; const char *name; } *g_nvt; static int g_nnvt;
static int cmpnvt(const void *a, const void *b) {
    uint32_t x = ((const uint32_t *)a)[0], y = ((const uint32_t *)b)[0]; return x < y ? -1 : x > y;
}
static void load_noesis_vtables(void) {  /* exportierte vtables ??_7Klasse@Noesis@@6B@ */
    IMAGE_NT_HEADERS64 *nt = (IMAGE_NT_HEADERS64 *)(uintptr_t)(g_nb + ((IMAGE_DOS_HEADER *)(uintptr_t)g_nb)->e_lfanew);
    IMAGE_DATA_DIRECTORY dd = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_EXPORT];
    IMAGE_EXPORT_DIRECTORY *ed = (IMAGE_EXPORT_DIRECTORY *)(uintptr_t)(g_nb + dd.VirtualAddress);
    uint32_t *nm = (uint32_t *)(uintptr_t)(g_nb + ed->AddressOfNames), *fn = (uint32_t *)(uintptr_t)(g_nb + ed->AddressOfFunctions);
    uint16_t *od = (uint16_t *)(uintptr_t)(g_nb + ed->AddressOfNameOrdinals);
    g_nvt = calloc(ed->NumberOfNames, sizeof *g_nvt);
    for (DWORD i = 0; i < ed->NumberOfNames; i++) {
        const char *s = (const char *)(uintptr_t)(g_nb + nm[i]);
        if (strncmp(s, "??_7", 4)) continue;
        g_nvt[g_nnvt].rva = fn[od[i]]; g_nvt[g_nnvt].name = s + 4; g_nnvt++;
    }
    qsort(g_nvt, g_nnvt, sizeof *g_nvt, cmpnvt);
}
static void vt_name(uint64_t vt, char *out, size_t n) {
    if (!vt) { snprintf(out, n, "(kein Objekt)"); return; }
    if (vt >= IMAGE_BASE && vt < IMAGE_BASE + 0x3000000) {   /* Spielklasse: RTTI */
        uint64_t col = 0; uint32_t c[6]; char nm[161] = {0};
        if (rdm(vt - 8, &col, 8) && rdm(col, c, 24) && c[0] == 1 && col - c[5] == IMAGE_BASE &&
            (rdm(IMAGE_BASE + c[3] + 16, nm, 160) || rdm(IMAGE_BASE + c[3] + 16, nm, 48))) {
            nm[160] = 0; snprintf(out, n, "%s", nm); return;
        }
        snprintf(out, n, "A+%#llx", (unsigned long long)(vt - IMAGE_BASE)); return;
    }
    if (vt >= g_nb && vt < g_nb + g_nsz) {                    /* Noesis-Klasse: exportierte vtable */
        uint32_t r = (uint32_t)(vt - g_nb); int lo = 0, hi = g_nnvt - 1;
        while (lo <= hi) {
            int m = (lo + hi) / 2;
            if (g_nvt[m].rva == r) { const char *s = g_nvt[m].name, *e = strstr(s, "@@6B");
                snprintf(out, n, "Noesis:%.*s", e ? (int)(e - s) : (int)strlen(s), s); return; }
            if (g_nvt[m].rva < r) lo = m + 1; else hi = m - 1;
        }
        snprintf(out, n, "N+%#x", r); return;
    }
    snprintf(out, n, "%#llx", (unsigned long long)vt);
}
static void sym_name(uint32_t s, char *out, size_t n) {
    uint64_t tbl = 0, p = 0; char b[97] = {0};
    if (s == 0) { snprintf(out, n, "(leer = alle)"); return; }
    if (s != 0xffffffffu && rdm(g_nb + 0x417890, &tbl, 8) && rdm(tbl + 8ull * s, &p, 8) && p && (rdm(p, b, 96) || rdm(p, b, 24))) {
        b[96] = 0;
        for (char *c = b; *c; c++) if ((unsigned char)*c < 32 || *c == '\t') *c = '?';
        snprintf(out, n, "%s", b); return;
    }
    snprintf(out, n, "#%u", s);
}
static void addr_name(uint64_t a, char *out, size_t n) {
    if (a >= IMAGE_BASE && a < IMAGE_BASE + 0x3000000) snprintf(out, n, "A+%#llx", (unsigned long long)(a - IMAGE_BASE));
    else if (a >= g_nb && a < g_nb + g_nsz) snprintf(out, n, "N+%#llx", (unsigned long long)(a - g_nb));
    else snprintf(out, n, "%#llx", (unsigned long long)a);
}
static int setup_noesis(void) {
    HMODULE h = NULL;
    for (int t = 0; t < 600 && !(h = GetModuleHandleA("Noesis.dll")); t++) Sleep(100);
    if (!h) { logf_("UI-Sonde: Noesis.dll nicht geladen"); return 0; }
    g_nb = (uint64_t)(uintptr_t)h;
    IMAGE_NT_HEADERS64 *nt = (IMAGE_NT_HEADERS64 *)(uintptr_t)(g_nb + ((IMAGE_DOS_HEADER *)h)->e_lfanew);
    g_nsz = nt->OptionalHeader.SizeOfImage;
    if (nt->FileHeader.TimeDateStamp != NOESIS_TS) {
        logf_("UI-Sonde: andere Noesis.dll (TimeDateStamp %#x statt %#x)", nt->FileHeader.TimeDateStamp, NOESIS_TS); return 0;
    }
    static const uint8_t symtab[7] = {0x48, 0x8b, 0x05, 0x84, 0xc5, 0x40, 0x00};   /* GetString: mov rax,[Symboltabelle] */
    if (memcmp((void *)(uintptr_t)(g_nb + 0xb305), symtab, 7)) { logf_("UI-Sonde: Symboltabelle nicht wie erwartet"); return 0; }
    void *hooks[3] = {(void *)h_onpc, (void *)h_upd, (void *)h_donpc};
    for (int i = 0; i < 3; i++) {
        uint64_t a = g_nb + ntargets[i].rva;
        if (ntargets[i].exp && (uint64_t)(uintptr_t)GetProcAddress(h, ntargets[i].exp) != a) {
            logf_("UI-Sonde: Export %d zeigt nicht auf RVA %#x", i, ntargets[i].rva); return 0;
        }
        if (memcmp((void *)(uintptr_t)a, ntargets[i].expect, 16)) { logf_("UI-Sonde: Bytes an Noesis+%#x passen nicht", ntargets[i].rva); return 0; }
    }
    memset(g_ah, 0xff, sizeof g_ah); memset(g_uh, 0xff, sizeof g_uh);
    load_noesis_vtables();
    for (int i = 0; i < 3; i++) {
        MH_STATUS s = MH_CreateHook((void *)(uintptr_t)(g_nb + ntargets[i].rva), hooks[i], &g_ntramp[i]);
        logf_("UI-Hook N%d Noesis+%#x: %s", i, ntargets[i].rva, MH_StatusToString(s));
        if (s != MH_OK) { for (int j = 0; j < i; j++) MH_RemoveHook((void *)(uintptr_t)(g_nb + ntargets[j].rva)); return 0; }
    }
    logf_("UI-Sonde bereit: Noesis.dll bei %#llx, %d exportierte vtables, UI-Thread %llu",
          (unsigned long long)g_nb, g_nnvt, (unsigned long long)g_ui_tid);
    return 1;
}
typedef struct { uint64_t calls, notif, upd, chg, ttop, tincl; } aprev_t;
static aprev_t g_ap[UK], g_up[UK];
static char *g_an[UK][2], *g_un[UK][2];
static uint64_t g_pframes, g_pother, g_pfull, g_pbc, g_pbch, g_pdeep;
static void ui_dump(FILE *f, uint64_t now_ns) {
    double us = 1e6 / (double)g_tsc_hz;
    unsigned long long ms = now_ns / 1000000ull;
    uint64_t fr = g_count[8], ot = g_ui_other, fu = g_ui_full, bc = g_bcalls, bch = g_bchg, dp = g_ui_deep;
    int na = g_akn, nu = g_ukn;
    fprintf(f, "T,%llu,%llu,%llu,%llu,%llu,%llu,%llu,%d,%d\n", ms, (unsigned long long)(fr - g_pframes), (unsigned long long)(bc - g_pbc),
            (unsigned long long)(bch - g_pbch), (unsigned long long)(ot - g_pother), (unsigned long long)(fu - g_pfull),
            (unsigned long long)(dp - g_pdeep), na, nu);
    g_pframes = fr; g_pother = ot; g_pfull = fu; g_pbc = bc; g_pbch = bch; g_pdeep = dp;
    for (int i = 0; i < na; i++) {
        akey_t *e = &g_ak[i]; aprev_t c = {e->calls, e->notif, e->upd, e->chg, e->ttop, e->tincl}, *p = &g_ap[i];
        if (c.calls == p->calls && c.upd == p->upd) continue;
        fprintf(f, "A,%llu,%d,%llu,%llu,%llu,%llu,%.0f,%.0f\n", ms, i, (unsigned long long)(c.calls - p->calls),
                (unsigned long long)(c.notif - p->notif), (unsigned long long)(c.upd - p->upd), (unsigned long long)(c.chg - p->chg),
                (c.ttop - p->ttop) * us, (c.tincl - p->tincl) * us);
        *p = c;
    }
    for (int i = 0; i < nu; i++) {
        ukey_t *e = &g_uk[i]; aprev_t c = {0, 0, e->upd, e->chg, e->ttop, e->tincl}, *p = &g_up[i];
        if (c.upd == p->upd) continue;
        fprintf(f, "U,%llu,%d,%llu,%llu,%.0f,%.0f\n", ms, i, (unsigned long long)(c.upd - p->upd), (unsigned long long)(c.chg - p->chg),
                (c.ttop - p->ttop) * us, (c.tincl - p->tincl) * us);
        *p = c;
    }
    fflush(f);
}
static void ui_keys(void) {
    char fn[MAX_PATH], tmp[MAX_PATH], b[256];
    snprintf(fn, sizeof fn, "%s\\ui-keys.txt", g_dir); snprintf(tmp, sizeof tmp, "%s\\ui-keys.tmp", g_dir);
    FILE *f = fopen(tmp, "w"); if (!f) return;
    int na = g_akn, nu = g_ukn;
    for (int i = 0; i < na; i++) {
        akey_t *e = &g_ak[i];
        if (!g_an[i][0]) { vt_name(e->vt, b, sizeof b); g_an[i][0] = _strdup(b); sym_name(e->sym, b, sizeof b); g_an[i][1] = _strdup(b); }
        addr_name(e->vt, b, sizeof b);
        fprintf(f, "A\t%d\t%s\t%s\t%u\t%s\t", i, b, g_an[i][0], e->sym, g_an[i][1]);
        for (uint32_t j = 0; j < e->ncal && j < NCAL; j++) {
            fputs(j ? " | " : "", f);
            for (int k = 0; k < NFR && e->cal[j][k]; k++) { addr_name(e->cal[j][k], b, sizeof b); fprintf(f, "%s%s", k ? "," : "", b); }
        }
        fputc('\n', f);
    }
    for (int i = 0; i < nu; i++) {
        ukey_t *e = &g_uk[i];
        if (!g_un[i][0]) {
            uint32_t s = 0xffffffffu;
            vt_name(e->vt, b, sizeof b); g_un[i][0] = _strdup(b);
            if (!rdm(e->dp + 0x10, &s, 4)) s = 0xffffffffu;
            sym_name(s, b, sizeof b); g_un[i][1] = _strdup(b);
        }
        addr_name(e->vt, b, sizeof b);
        fprintf(f, "U\t%d\t%s\t%s\t%#llx\t%s\n", i, b, g_un[i][0], (unsigned long long)e->dp, g_un[i][1]);
    }
    fclose(f);
    MoveFileExA(tmp, fn, MOVEFILE_REPLACE_EXISTING);
}

static DWORD WINAPI worker(LPVOID unused) {
    (void)unused;
    HMODULE exe = GetModuleHandleA(NULL);
    if ((uint64_t)exe != IMAGE_BASE) { logf_("AOW4.exe nicht bei 0x140000000 (%p), keine Hooks", exe); return 0; }
    IMAGE_NT_HEADERS64 *nt = (IMAGE_NT_HEADERS64 *)((char *)exe + ((IMAGE_DOS_HEADER *)exe)->e_lfanew);
    if (nt->FileHeader.TimeDateStamp != BUILD_TIMESTAMP) {
        logf_("Anderer Spiel-Build (TimeDateStamp %#x statt %#x), keine Hooks", nt->FileHeader.TimeDateStamp, BUILD_TIMESTAMP);
        return 0;
    }
    /* auf Entschlüsselung warten: max. 10 min */
    int ok = 0;
    for (int t = 0; t < 6000 && !ok; t++) {
        ok = 1;
        for (int i = 0; i < NT; i++) ok &= bytes_ok(i) && is_exec(i);
        if (!ok) Sleep(100);
    }
    if (!ok) {
        for (int i = 0; i < NT; i++) logf_("Ziel %d %s: Bytes %s, Schutz %#lx", i, targets[i].name, bytes_ok(i) ? "ok" : "PASSEN NICHT", prot(i));
        logf_("Nicht alle Zielbytes passen, keine Hooks");
        return 0;
    }
    logf_("Code entschlüsselt und ausführbar (Schutz %#lx), setze Hooks", prot(0));
    Sleep(2000);  /* SteamStub-Stub sicher fertig, bevor gepatcht wird */
    if (MH_Initialize() != MH_OK) { logf_("MH_Initialize fehlgeschlagen"); return 0; }
    for (int i = 0; i < NT; i++) {
        MH_STATUS s = MH_CreateHook((void *)(IMAGE_BASE + targets[i].rva), targets[i].stub, &g_tramp[i]);
        logf_("Hook %d %s: %s", i, targets[i].name, MH_StatusToString(s));
        if (s != MH_OK) { MH_Uninitialize(); return 0; }
    }
    int ui = g_uiprobe && setup_noesis();
    if (g_uiprobe && !ui) logf_("UI-Sonde NICHT aktiv (siehe oben), Rest läuft normal");
    MH_STATUS s = MH_EnableHook(MH_ALL_HOOKS);
    logf_("Hooks aktiv: %s", MH_StatusToString(s));
    if (s != MH_OK) return 0;
    FILE *fui = NULL;
    if (ui) {
        char f2[MAX_PATH]; snprintf(f2, sizeof f2, "%s\\ui.csv", g_dir); fui = fopen(f2, "w");
        if (fui) fprintf(fui, "# T,unix_ms,Bilder(GCMViewer),N2-Aufrufe,N2 geaendert,N0 andere Threads,Tabelle voll,zu tief,Schluessel A,Schluessel U\n"
                              "# A,unix_ms,Schluessel,Aufrufe,Meldungen,Zielaktualisierungen,davon geaendert,us oben,us inklusiv\n"
                              "# U,unix_ms,Schluessel,Zielaktualisierungen,davon geaendert,us oben,us inklusiv\n");
    }
    int keytick = 0;

    char fn[MAX_PATH];
    snprintf(fn, sizeof fn, "%s\\rec.bin", g_dir); FILE *frec = fopen(fn, "wb");
    snprintf(fn, sizeof fn, "%s\\cnt.bin", g_dir); FILE *fcnt = fopen(fn, "wb");
    snprintf(fn, sizeof fn, "%s\\cal.txt", g_dir); FILE *fcal = fopen(fn, "w");
    snprintf(fn, sizeof fn, "%s\\snap.bin", g_dir); FILE *fsnap = fopen(fn, "wb");
    snprintf(fn, sizeof fn, "%s\\views.bin", g_dir); FILE *fviews = fopen(fn, "wb");
    snprintf(fn, sizeof fn, "%s\\sonde.txt", g_dir); g_probef = fopen(fn, "w");
    if (!frec || !fcnt || !fcal || !fsnap) { logf_("Ausgabedateien nicht anlegbar"); return 0; }

    int64_t done = 0, prev = 0; uint64_t lastcal = 0, lost = 0, n = 0;
    int64_t sdone = 0, sprev = 0; uint64_t slost = 0, sn = 0;
    int tick = 0;
    for (;;) {
        Sleep(2);
        if (fviews && ++tick % 25 == 0) poll_views(fviews);  /* ~alle 50 ms */
        uint64_t c[2] = {__rdtsc(), g_count[1]};
        fwrite(c, sizeof c, 1, fcnt);
        /* bis zum Stand der vorigen Runde schreiben: diese Einträge sind sicher fertig beschrieben */
        int64_t pos = g_pos, upto = prev; prev = pos;
        if (upto - done > (int64_t)RING) { lost += upto - done - RING; done = upto - RING; }
        while (done < upto) {
            int64_t a = done & (RING - 1), cnt = upto - done;
            if (cnt > (int64_t)RING - a) cnt = RING - a;
            fwrite(&g_ring[a], sizeof(rec_t), cnt, frec);
            done += cnt; n += cnt;
        }
        int64_t spos = g_spos, supto = sprev; sprev = spos;
        if (supto - sdone > SNAP) { slost += supto - sdone - SNAP; sdone = supto - SNAP; }
        while (sdone < supto) {
            int64_t a = sdone & (SNAP - 1), cnt = supto - sdone;
            if (cnt > SNAP - a) cnt = SNAP - a;
            fwrite(&g_snap[a], sizeof(snap_t), cnt, fsnap);
            sdone += cnt; sn += cnt;
        }
        uint64_t now = unix_ns();
        if (now - lastcal > 1000000000ull) {
            uint64_t t1 = __rdtsc(), u = unix_ns(), t2 = __rdtsc();
            fprintf(fcal, "%llu %llu\n", (unsigned long long)((t1 + t2) / 2), (unsigned long long)u);
            fflush(fcal); fflush(frec); fflush(fcnt); fflush(fsnap); if (fviews) fflush(fviews);
            if (fui) { ui_dump(fui, now); if (++keytick % 10 == 1) ui_keys(); }
            if (lastcal == 0 || (now / 1000000000ull) % 30 == 0)
                logf_("Einträge %llu, verloren %llu, Zähler Ziel 1: %llu, View-Updates: %llu, Views aktuell %d, Armee-Modell-Prüfungen %llu, davon Abbau verschoben %llu, nach Ablauf abgebaut %llu, behalten jetzt %d, eingefroren %llu, aufgetaut %llu, verworfen %llu, Stack-Schnappschüsse %llu (verloren %llu)",
                      (unsigned long long)n, (unsigned long long)lost, (unsigned long long)g_count[1], (unsigned long long)g_count[4], g_nprev, (unsigned long long)g_count[11], (unsigned long long)g_count[10], (unsigned long long)g_count[12], g_kn, (unsigned long long)g_count[13], (unsigned long long)g_count[14], (unsigned long long)g_count[15],
                      (unsigned long long)sn, (unsigned long long)slost);
            if (fui && (lastcal == 0 || (now / 1000000000ull) % 30 == 0))
                logf_("UI-Sonde: Schlüssel A %d, U %d, N0 andere Threads %llu (erster: %llu), Tabelle voll %llu, zu tief %llu, N2 %llu (geändert %llu)",
                      g_akn, g_ukn, (unsigned long long)g_ui_other, (unsigned long long)g_ui_other_tid, (unsigned long long)g_ui_full, (unsigned long long)g_ui_deep,
                      (unsigned long long)g_bcalls, (unsigned long long)g_bchg);
            lastcal = now;
        }
    }
    return 0;
}

static void load_real(void) {
    char p[MAX_PATH];
    GetSystemDirectoryA(p, MAX_PATH);
    strcat(p, "\\version.dll");
    HMODULE h = LoadLibraryA(p);
    for (int i = 0; i < 14; i++) g_real[i] = h ? (void *)GetProcAddress(h, real_names[i]) : NULL;
    logf_("echte version.dll: %s -> %p", p, h);
}

BOOL WINAPI DllMain(HINSTANCE inst, DWORD reason, LPVOID res) {
    (void)res;
    if (reason != DLL_PROCESS_ATTACH) return TRUE;
    DisableThreadLibraryCalls(inst);
    if (!GetEnvironmentVariableA("AOP_MEASURE_DIR", g_work, MAX_PATH) || !g_work[0]) {
        GetModuleFileNameA(inst, g_work, MAX_PATH); char *s = strrchr(g_work, '\\'); if (s) *s = 0; }
    { size_t l = strlen(g_work); if (l && g_work[l - 1] == '\\') g_work[l - 1] = 0; }
    read_ini();
    { int o = find_ov("KEEPALIVE"); g_keepalive = o >= 0 && g_ov[o].val; }
    { int o = find_ov("FREEZE"); if (o >= 0) g_freeze = g_ov[o].val != 0; }
    { int o = find_ov("PROBE_MAX"); if (o >= 0) g_probe_max = (int)g_ov[o].val; }
    { int o = find_ov("KEEPALIVE_S"); if (o >= 0) g_keep_s = g_ov[o].val; }
    { int o = find_ov("KEEPALIVE_MAX"); if (o >= 0) g_keep_max = (int)g_ov[o].val; if (g_keep_max > KH / 2) g_keep_max = KH / 2; }
    { LARGE_INTEGER f; QueryPerformanceFrequency(&f); uint64_t q0, q1, t0 = __rdtsc(); QueryPerformanceCounter((LARGE_INTEGER *)&q0);
      Sleep(50); uint64_t t1 = __rdtsc(); QueryPerformanceCounter((LARGE_INTEGER *)&q1);
      g_tsc_hz = (uint64_t)((double)(t1 - t0) * f.QuadPart / (double)(q1 - q0)); }
    { int o = find_ov("SNAPSHOTS"); g_main_tid = (o >= 0 && g_ov[o].val) ? GetCurrentThreadId() : (uint64_t)-1; }
    { int o = find_ov("UIPROBE"); g_uiprobe = o >= 0 && g_ov[o].val; }
    g_ui_tid = GetCurrentThreadId();   /* DllMain läuft beim Prozessstart auf dem Hauptthread (= UI-Thread) */
    { IMAGE_NT_HEADERS64 *nt = (IMAGE_NT_HEADERS64 *)((char *)inst + ((IMAGE_DOS_HEADER *)inst)->e_lfanew);
      g_selfb = (uint64_t)(uintptr_t)inst; g_selfe = g_selfb + nt->OptionalHeader.SizeOfImage; }
    char e[8];
    BOOL off = GetEnvironmentVariableA("AOW4HOOK", e, sizeof e) && e[0] == '0';
    /* nur im Spiel selbst aktiv, nicht im Launcher oder in Hilfsprogrammen */
    char me[MAX_PATH]; GetModuleFileNameA(NULL, me, MAX_PATH);
    const char *b = strrchr(me, '\\'); b = b ? b + 1 : me;
    BOOL game = _stricmp(b, "AOW4.exe") == 0;
    if (!off && game) {
        SYSTEMTIME st; GetLocalTime(&st);
        snprintf(g_dir, sizeof g_dir, "%s\\messungen\\hook\\%04d%02d%02d-%02d%02d%02d", g_work,
                 st.wYear, st.wMonth, st.wDay, st.wHour, st.wMinute, st.wSecond);
        { char md[MAX_PATH + 32]; snprintf(md, sizeof md, "%s\\messungen", g_work); CreateDirectoryA(md, NULL);
          snprintf(md, sizeof md, "%s\\messungen\\hook", g_work); CreateDirectoryA(md, NULL); }
        CreateDirectoryA(g_dir, NULL);
        char fn[MAX_PATH]; snprintf(fn, sizeof fn, "%s\\log.txt", g_dir);
        g_log = fopen(fn, "w");
        logf_("AoW4-Mess-DLL v11 geladen in %s, Hauptthread %llu (Schnappschüsse: %s), UI-Sonde: %s", me, (unsigned long long)g_ui_tid,
              g_main_tid == (uint64_t)-1 ? "aus" : "an", g_uiprobe ? "AN" : "aus");
        for (int i = 0; i < g_nov; i++) logf_("ini: %s = %g", g_ov[i].name, g_ov[i].val);
        logf_("Keep-Alive für Armee-Modelle: %s (max. %.0f s [-1 = unbegrenzt], max. %d Armeen), Einfrieren: %s, TSC %.3f GHz",
              g_keepalive ? "AN" : "aus", g_keep_s, g_keep_max, g_freeze ? "AN" : "aus", g_tsc_hz / 1e9);
        snprintf(fn, sizeof fn, "%s\\schalter.txt", g_dir); g_swf = fopen(fn, "w");
    }
    load_real();
    if (!off && game) CloseHandle(CreateThread(NULL, 0, worker, NULL, 0, NULL));
    return TRUE;
}
