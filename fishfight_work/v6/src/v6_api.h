#ifndef FISHFIGHT_V6_API_H
#define FISHFIGHT_V6_API_H

/* Public, allocation-owning interfaces used by the Windows live loop.
 * The detector and timing agent remain separate translation units so their
 * static implementation details cannot collide with the Win32 runtime. */
typedef struct {
    int found, needle_at_end;
    float x0, x1, y0, y1, needle_y, zone_top, zone_bot;
    float needle_pos, zone_lo, zone_hi, conf, score;
} V6PublicResult;

int v6_public_detect(const unsigned char *bgra, int w, int h, V6PublicResult *out);

typedef void V6Agent;
V6Agent *v6_agent_create(void);
void v6_agent_destroy(V6Agent *g);
void v6_agent_start_match(V6Agent *g);
void v6_agent_start_round(V6Agent *g);
void v6_agent_set_zone(V6Agent *g, double lo, double hi);
double v6_agent_update(V6Agent *g, double t, double pos, int valid);
void v6_agent_feedback(V6Agent *g, double ts, double p_reg);
double v6_agent_tau_ms(const V6Agent *g);
void v6_agent_set_tau(V6Agent *g, double tau_seconds);

#endif
