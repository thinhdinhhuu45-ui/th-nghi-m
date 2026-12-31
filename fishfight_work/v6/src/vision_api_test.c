#include "vision_v6.c"
#include <time.h>

static double api_now(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec * 1e-9;
}

static int read_bgra(const char *path, int w, int h, unsigned char **out) {
    if (w <= 0 || h <= 0) return 0;
    size_t n = (size_t)w * (size_t)h * 4;
    FILE *f = fopen(path, "rb");
    if (!f) return 0;
    unsigned char *p = (unsigned char *)malloc(n);
    if (!p) { fclose(f); return 0; }
    size_t got = fread(p, 1, n, f);
    fclose(f);
    if (got != n) { free(p); return 0; }
    *out = p;
    return 1;
}

static void print_public_result(const char *name, const V6PublicResult *r, double ms) {
    if (!r->found) {
        printf("%s NOTFOUND find_ms=%.3f\n", name, ms);
        return;
    }
    printf("%s VERT box=%d,%d,%d,%d needle=%.9g zlo=%.9g zhi=%.9g top=%d bot=%d L=%d cols=%d,%d gain=1.00/1.00 find_ms=%.3f meas_ms=%.3f full_x0=%.9g full_x1=%.9g full_y0=%.9g full_y1=%.9g full_needle_y=%.9g full_zone_top=%.9g full_zone_bot=%.9g full_conf=%.9g full_score=%.9g\n",
           name, (int)r->x0, (int)r->x1, (int)r->y0, (int)r->y1,
           r->needle_pos, r->zone_lo, r->zone_hi, (int)r->y0, (int)r->y1,
           (int)(r->y1-r->y0), (int)r->x0, (int)r->x1, ms, ms,
           r->x0, r->x1, r->y0, r->y1, r->needle_y, r->zone_top,
           r->zone_bot, r->conf, r->score);
}

static int run_list(const char *list_path) {
    FILE *f = fopen(list_path, "r");
    if (!f) return 2;
    char line[4096];
    while (fgets(line, sizeof line, f)) {
        char path[4000];
        int w, h;
        if (sscanf(line, "%3999s %d %d", path, &w, &h) != 3) continue;
        unsigned char *pixels = NULL;
        if (!read_bgra(path, w, h, &pixels)) continue;
        const char *name = strrchr(path, '/');
        name = name ? name + 1 : path;
        double t0 = api_now();
        V6PublicResult result;
        int ok = v6_public_detect(pixels, w, h, &result);
        double ms = (api_now() - t0) * 1000.0;
        if (!ok) memset(&result, 0, sizeof result);
        print_public_result(name, &result, ms);
        free(pixels);
    }
    fclose(f);
    return 0;
}

int main(int argc, char **argv) {
    if (argc == 3 && strcmp(argv[1], "vis") == 0) return run_list(argv[2]);
    /* Keep the original single-file mode for direct API smoke tests. */
    if (argc != 4) return 2;
    int w = atoi(argv[2]), h = atoi(argv[3]);
    unsigned char *pixels = NULL;
    if (!read_bgra(argv[1], w, h, &pixels)) return 2;
    V6PublicResult r;
    int ok = v6_public_detect(pixels, w, h, &r);
    free(pixels);
    if (!ok) { puts("NOTFOUND"); return 0; }
    printf("FOUND box=%.0f,%.0f,%.0f,%.0f needle=%.9g zlo=%.9g zhi=%.9g conf=%.9g\n",
           r.x0, r.x1, r.y0, r.y1, r.needle_pos, r.zone_lo, r.zone_hi, r.conf);
    return 0;
}
