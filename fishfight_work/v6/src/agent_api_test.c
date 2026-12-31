#include "agent_locked_port.c"

static int run_api_agent(void) {
    V6Agent *g = v6_agent_create();
    if (!g) return 2;
    char line[256];
    while (fgets(line, sizeof line, stdin)) {
        if (line[0] == 'M') v6_agent_start_match(g);
        else if (line[0] == 'R') v6_agent_start_round(g);
        else if (line[0] == 'Z') {
            double lo, hi;
            if (sscanf(line + 1, "%lf %lf", &lo, &hi) == 2)
                v6_agent_set_zone(g, lo, hi);
        } else if (line[0] == 'U') {
            double t, ts;
            char pos[64];
            if (sscanf(line + 1, "%lf %63s", &t, pos) != 2) continue;
            if (strcmp(pos, "none") == 0) ts = v6_agent_update(g, t, 0.0, 0);
            else ts = v6_agent_update(g, t, atof(pos), 1);
            printf("%.17g\n", ts);
            fflush(stdout);
        } else if (line[0] == 'F') {
            double ts, p_reg;
            if (sscanf(line + 1, "%lf %lf", &ts, &p_reg) == 2)
                v6_agent_feedback(g, ts, p_reg);
        } else if (line[0] == 'T') {
            printf("%.17g\n", v6_agent_tau_ms(g));
            fflush(stdout);
        } else if (line[0] == 'Q') break;
    }
    v6_agent_destroy(g);
    return 0;
}

int main(int argc, char **argv) {
    if (argc == 2 && strcmp(argv[1], "agent") == 0) return run_api_agent();
    if (argc != 1) return 2;
    V6Agent *g = v6_agent_create();
    if (!g) return 2;
    v6_agent_start_match(g);
    v6_agent_start_round(g);
    v6_agent_set_zone(g, 0.4, 0.6);
    for (int i = 0; i < 40; i++) {
        double t = i / 120.0;
        double p = 0.5 + 0.2 * tri(t * 1.7);
        double ts = v6_agent_update(g, t, p, 1);
        if (ts >= 0) printf("PLAN %.17g\n", ts);
    }
    v6_agent_feedback(g, 0.25, 0.5);
    printf("TAU %.17g\n", v6_agent_tau_ms(g));
    v6_agent_destroy(g);
    return 0;
}
