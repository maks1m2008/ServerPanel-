// Seed search for Server Panel, compiled to web/seeds.wasm (see build.sh here).
// Uses cubiomes (MIT licence), which repeats Minecraft's own world generation.
//
// The search does not try to be complete: seeds are random, and biomes are looked up on a grid.
// Everything it does report was computed at that exact position.
#include "finders.h"
#include "generator.h"
#include "util.h"
#include <stdlib.h>
#include <string.h>

#define EXPORT(n) __attribute__((export_name(#n))) n
#define MAXC 16
#define SLACK 256          // how far from 0, 0 the spawn usually is
#define UPPERS 24          // tries per structure layout: layouts depend on the lower 48 bits only

typedef struct { int kind, id, dim, radius, y; } Cond;      // kind 0 structure, 1 biome
typedef struct { int64_t seed; int32_t sx, sz; int32_t at[MAXC][3]; } Result;
typedef struct { int16_t x, z; int32_t d2; } Off;

static int MC, nc, ncells, step, reach, cachelen;
static Cond C[MAXC];
static Result R;
static Generator G[2];     // Overworld, Nether
static int ready[2];
static uint64_t rs;
static Off *cells;
static int *cache;

int EXPORT(version)(const char *s) { return str2mc(s); }
char *EXPORT(text)(void) { static char b[64]; return b; }
Result *EXPORT(result)(void) { return &R; }

static int dim_of(int kind, int id) {
    if (kind) return getDimension(id);
    StructureConfig c;
    return id != Stronghold && getStructureConfig(id, MC, &c) ? c.dim : 0;
}

/// Name of a structure or biome in this version, or 0 if it does not exist there.
const char *EXPORT(name)(int mc, int kind, int id) {
    if (kind) return biomeExists(mc, id) && (isOverworld(mc, id) || (mc >= MC_1_16_1 && getDimension(id) == DIM_NETHER)) ? biome2str(mc, id) : 0;
    StructureConfig c;
    return id == Stronghold ? "stronghold" : getStructureConfig(id, mc, &c) ? struct2str(id) : 0;
}

static int by_d(const void *a, const void *b) { return ((Off *)a)->d2 - ((Off *)b)->d2; }

void EXPORT(setup)(int mc, uint32_t r0, uint32_t r1) {
    MC = mc; nc = 0; rs = (uint64_t)r1 << 32 | r0;
    setupGenerator(&G[0], mc, FORCE_OCEAN_VARIANTS); setupGenerator(&G[1], mc, 0);
    cachelen = getMinCacheSize(&G[0], 4, 1, 1, 1);
    int n = getMinCacheSize(&G[1], 4, 1, 1, 1); if (n > cachelen) cachelen = n;
    free(cache); cache = calloc(cachelen + 16, sizeof(int));
}

int EXPORT(add)(int kind, int id, int radius) {
    if (nc == MAXC) return 0;
    // cave biomes lie below the surface; the others are the same all the way up
    int y = id == deep_dark ? -52 : id == lush_caves || id == dripstone_caves || id == sulfur_caves || id == ice_caves ? 0 : 256;
    C[nc++] = (Cond){kind, id, dim_of(kind, id), radius, kind ? y : 0};
    int m = 0, low = 1 << 30;
    for (int i = 0; i < nc; i++) if (C[i].kind) { if (C[i].radius > m) m = C[i].radius; if (C[i].radius < low) low = C[i].radius; }
    free(cells); cells = 0; ncells = 0;
    if (!m) return 1;
    step = low / 8; if (step < 8) step = 8; if (step > 48) step = 48; if (step < m / 60) step = m / 60;
    step &= ~3;
    int k = m / step;
    reach = m;
    cells = malloc(sizeof(Off) * (2 * k + 1) * (2 * k + 1));
    for (int z = -k; z <= k; z++) for (int x = -k; x <= k; x++) {
        int d = (x * x + z * z) * step * step;
        if (d <= m * m) cells[ncells++] = (Off){x * step, z * step, d};
    }
    qsort(cells, ncells, sizeof(Off), by_d);
    return 1;
}

static uint64_t rnd(void) { uint64_t z = (rs += 0x9e3779b97f4a7c15ULL); z = (z ^ z >> 30) * 0xbf58476d1ce4e5b9ULL; z = (z ^ z >> 27) * 0x94d049bb133111ebULL; return z ^ z >> 31; }
static Generator *gen(int dim, uint64_t seed) {
    int i = dim == DIM_NETHER;
    if (!ready[i]) { applySeed(&G[i], dim, seed); ready[i] = 1; }
    return &G[i];
}

/// Nearest structure within r of (cx, cz). check=0: only where it could be, before looking at biomes.
static int structure(const Cond *c, uint64_t seed, int cx, int cz, int r, int check, int nearest, int32_t *at) {
    int64_t best = (int64_t)r * r + 1;
    if (c->id == Stronghold) {
        StrongholdIter sh;
        initFirstStronghold(&sh, MC, seed);
        if (!check) return 1;
        for (int i = 0; i < 3; i++) {
            if (nextStronghold(&sh, gen(0, seed)) < 0) break;
            int64_t dx = sh.pos.x - cx, dz = sh.pos.z - cz, d = dx * dx + dz * dz;
            if (d < best) { best = d; at[0] = sh.pos.x; at[2] = sh.pos.z; }
        }
        return best <= (int64_t)r * r;
    }
    StructureConfig sc;
    if (!getStructureConfig(c->id, MC, &sc)) return 0;
    int w = sc.regionSize * 16, found = 0;
    int x0 = floordiv(cx - r, w), x1 = floordiv(cx + r, w), z0 = floordiv(cz - r, w), z1 = floordiv(cz + r, w);
    for (int z = z0; z <= z1; z++) for (int x = x0; x <= x1; x++) {
        Pos p;
        if (!getStructurePos(c->id, MC, seed, x, z, &p)) continue;
        int64_t dx = p.x - cx, dz = p.z - cz, d = dx * dx + dz * dz;
        if (d >= best) continue;
        if (!check) return 1;
        Generator *g = gen(c->dim, seed);
        if (!isViableStructurePos(c->id, g, p.x, p.z, 0) || !isViableStructureTerrain(c->id, g, p.x, p.z)) continue;
        best = d; found = 1; at[0] = p.x; at[1] = 0; at[2] = p.z;
        if (!nearest) return 1;
    }
    return found;
}

static int biome_at(Generator *g, int x, int y, int z) {
    Range r = {4, x >> 2, z >> 2, 1, 1, y >> 2, 1};
    return genBiomes(g, cache, r) ? none : cache[0];
}

/// Up to 1.17 single positions are slow and whole areas are fast. This makes the area around a point.
static int area(Generator *g, int scale, int cx, int cz, int radius, Range *r) {
    int a = floordiv(cx - radius, scale), b = floordiv(cz - radius, scale), n = 2 * radius / scale + 2;
    *r = (Range){scale, a, b, n, n, scale == 4 ? 15 : 0, 1};
    int need = getMinCacheSize(g, scale, n, 1, n);
    if (need > cachelen) { free(cache); cache = calloc((cachelen = need) + 16, sizeof(int)); }
    return cache && !genBiomes(g, cache, *r);
}

/// All biome conditions of one dimension and height in a single walk outwards.
static int biomes(uint64_t seed, int dim, int y, int cx, int cz) {
    int left = 0, open[MAXC];
    for (int i = 0; i < nc; i++) if (C[i].kind && C[i].dim == dim && C[i].y == y) open[left++] = i;
    if (!left) return 1;
    Generator *g = gen(dim, seed);
    int flat = dim == 0 && MC <= MC_1_17;
    Range r;
    if (flat && !area(g, 4, cx, cz, reach, &r)) return 0;
    for (int k = 0; k < ncells; k++) {
        const Off *o = &cells[k];
        for (int j = 0; j < left; j++) if (o->d2 > C[open[j]].radius * C[open[j]].radius) return 0;
        int x = cx + o->x, z = cz + o->z, id = flat ? cache[((z >> 2) - r.z) * r.sx + (x >> 2) - r.x] : biome_at(g, x, y, z);
        for (int j = 0; j < left; j++) if (C[open[j]].id == id) {
            int32_t *at = R.at[open[j]];
            at[0] = x; at[1] = y == 256 ? 0 : y; at[2] = z;
            open[j--] = open[--left];
        }
        if (!left) return 1;
    }
    return 0;
}

/// Quick look around 0, 0 before the slow work of finding the spawn. May drop a good seed, never mind.
static int promising(uint64_t seed) {
    for (int i = 0; i < nc; i++) {
        int32_t at[3];
        if (!C[i].kind && C[i].id != Stronghold && !structure(&C[i], seed, 0, 0, C[i].radius + (C[i].dim == DIM_NETHER ? SLACK / 8 : SLACK), 1, 0, at)) return 0;
    }
    for (int i = 0; i < nc; i++) if (C[i].kind) {
        int id = C[i].id, flat = C[i].dim == 0 && MC <= MC_1_17;
        if (flat && (id == river || id == frozen_river)) continue;     // too thin for the coarse map
        int s = C[i].dim == DIM_NETHER ? 32 : 64, r = C[i].radius + (C[i].dim == DIM_NETHER ? SLACK / 8 : SLACK), k = r / s, hit = 0;
        if (s < r / 12) k = r / (s = r / 12 & ~3);
        Generator *g = gen(C[i].dim, seed);
        if (flat) {
            Range a;
            if (!area(g, 16, 0, 0, r, &a)) return 0;
            for (int j = a.sx * a.sz; j-- && !hit; ) hit = cache[j] == id;
        } else for (int z = -k; z <= k && !hit; z++) for (int x = -k; x <= k && !hit; x++)
            hit = biome_at(g, x * s, C[i].y, z * s) == id;
        if (!hit) return 0;
    }
    return 1;
}

static int matches(uint64_t seed, Pos s, int nearest) {
    for (int i = 0; i < nc; i++) {
        int f = C[i].dim == DIM_NETHER ? 8 : 1;     // where a portal at spawn leads
        if (!C[i].kind && C[i].id != Stronghold && !structure(&C[i], seed, s.x / f, s.z / f, C[i].radius, 1, nearest, R.at[i])) return 0;
    }
    if (!(biomes(seed, 0, 256, s.x, s.z) && biomes(seed, 0, 0, s.x, s.z) && biomes(seed, 0, -52, s.x, s.z)
        && biomes(seed, DIM_NETHER, 256, s.x / 8, s.z / 8))) return 0;
    for (int i = 0; i < nc; i++)                    // slowest, so last
        if (!C[i].kind && C[i].id == Stronghold && !structure(&C[i], seed, s.x, s.z, C[i].radius, 1, 1, R.at[i])) return 0;
    return 1;
}

/// Full check of one seed. Fills the result with the spawn and the nearest places.
int EXPORT(check)(uint32_t lo, uint32_t hi) {
    uint64_t seed = (uint64_t)hi << 32 | lo;
    ready[0] = ready[1] = 0;
    memset(R.at, 0, sizeof R.at);
    Pos s = getSpawn(gen(0, seed));
    R.seed = (int64_t)seed; R.sx = s.x; R.sz = s.z;
    return matches(seed, s, 1);
}

/// Tries about n seeds. Returns how many were tried; negative means the last one matched.
int EXPORT(search)(int n) {
    int done = 0;
    while (done < n) {
        uint64_t low = rnd() & 0xffffffffffffULL;
        int ok = 1, any = 0;
        for (int i = 0; i < nc && ok; i++) if (!C[i].kind) {
            int f = C[i].dim == DIM_NETHER ? 8 : 1;
            any = 1; ok = structure(&C[i], low, 0, 0, C[i].radius + SLACK / f, 0, 0, 0);
        }
        if (!ok) { done++; continue; }
        for (int u = any ? UPPERS : 1; u--; ) {
            uint64_t seed = low | rnd() << 48;
            done++;
            if (!seed) continue;
            ready[0] = ready[1] = 0;
            if (!promising(seed)) continue;
            Pos s = estimateSpawn(gen(0, seed), 0);
            if (matches(seed, s, 0) && check((uint32_t)seed, seed >> 32)) return -done;
        }
    }
    return done;
}
