#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

/* ============================================================================
 * 1. Fast disposition stamper (replaces program/views/leaf.py:_walk_stamp)
 * ============================================================================ */

static int stamp_walk(
    PyObject *obj,
    const char *prefix,
    Py_ssize_t plen,
    PyObject *skip_set,
    PyObject *default_entry,
    PyObject *out_dict
) {
    if (PyDict_CheckExact(obj)) {
        PyObject *key, *val;
        Py_ssize_t pos = 0;
        while (PyDict_Next(obj, &pos, &key, &val)) {
            if (!PyUnicode_CheckExact(key)) continue;
            if (skip_set != NULL && PySet_Contains(skip_set, key) == 1) continue;
            Py_ssize_t klen;
            const char *kstr = PyUnicode_AsUTF8AndSize(key, &klen);
            if (!kstr) return -1;

            char stack_buf[512];
            Py_ssize_t nlen = plen ? (plen + 1 + klen) : klen;
            char *nbuf = (nlen < (Py_ssize_t)sizeof(stack_buf)) ? stack_buf : (char *)malloc((size_t)nlen + 1);
            if (!nbuf) { PyErr_NoMemory(); return -1; }
            if (plen) {
                memcpy(nbuf, prefix, (size_t)plen);
                nbuf[plen] = '.';
                memcpy(nbuf + plen + 1, kstr, (size_t)klen);
            } else {
                memcpy(nbuf, kstr, (size_t)klen);
            }
            nbuf[nlen] = '\0';

            int rc = 0;
            if (PyFloat_CheckExact(val)) {
                PyObject *path_obj = PyUnicode_FromStringAndSize(nbuf, nlen);
                if (!path_obj) { rc = -1; }
                else {
                    rc = PyDict_SetItem(out_dict, path_obj, default_entry);
                    Py_DECREF(path_obj);
                }
            } else if (PyDict_CheckExact(val) || PyList_CheckExact(val) || PyTuple_CheckExact(val)) {
                rc = stamp_walk(val, nbuf, nlen, NULL, default_entry, out_dict);
            }

            if (nbuf != stack_buf) free(nbuf);
            if (rc < 0) return -1;
        }
        return 0;
    }
    if (PyList_CheckExact(obj) || PyTuple_CheckExact(obj)) {
        Py_ssize_t n = PyList_CheckExact(obj) ? PyList_GET_SIZE(obj) : PyTuple_GET_SIZE(obj);
        PyObject **items = PyList_CheckExact(obj) ? ((PyListObject *)obj)->ob_item : ((PyTupleObject *)obj)->ob_item;
        for (Py_ssize_t i = 0; i < n; i++) {
            PyObject *val = items[i];
            int is_num = PyFloat_CheckExact(val);
            int is_cont = !is_num && (PyDict_CheckExact(val) || PyList_CheckExact(val) || PyTuple_CheckExact(val));
            if (!is_num && !is_cont) continue;

            char idx_buf[32];
            int ilen = snprintf(idx_buf, sizeof(idx_buf), "[%zd]", i);
            char stack_buf[512];
            Py_ssize_t nlen = plen + ilen;
            char *nbuf = (nlen < (Py_ssize_t)sizeof(stack_buf)) ? stack_buf : (char *)malloc((size_t)nlen + 1);
            if (!nbuf) { PyErr_NoMemory(); return -1; }
            if (plen) memcpy(nbuf, prefix, (size_t)plen);
            memcpy(nbuf + plen, idx_buf, (size_t)ilen);
            nbuf[nlen] = '\0';

            int rc = 0;
            if (is_num) {
                PyObject *path_obj = PyUnicode_FromStringAndSize(nbuf, nlen);
                if (!path_obj) { rc = -1; }
                else {
                    rc = PyDict_SetItem(out_dict, path_obj, default_entry);
                    Py_DECREF(path_obj);
                }
            } else {
                rc = stamp_walk(val, nbuf, nlen, NULL, default_entry, out_dict);
            }
            if (nbuf != stack_buf) free(nbuf);
            if (rc < 0) return -1;
        }
        return 0;
    }
    return 0;
}

static PyObject *py_stamp_dispositions(PyObject *self, PyObject *args) {
    PyObject *obj, *skip_obj, *default_entry, *out_dict;
    const char *prefix = "";
    Py_ssize_t plen = 0;
    if (!PyArg_ParseTuple(args, "OOOO|s#", &obj, &skip_obj, &default_entry, &out_dict, &prefix, &plen)) return NULL;
    if (!PyDict_CheckExact(out_dict)) {
        PyErr_SetString(PyExc_TypeError, "out_dict must be a dict");
        return NULL;
    }
    PyObject *skip_set = (skip_obj == Py_None) ? NULL : skip_obj;
    if (skip_set && !PyAnySet_Check(skip_set)) {
        PyErr_SetString(PyExc_TypeError, "skip_keys must be a set or frozenset or None");
        return NULL;
    }
    if (PyFloat_CheckExact(obj)) {
        PyObject *path_obj = PyUnicode_FromStringAndSize(prefix, plen);
        if (!path_obj) return NULL;
        int rc = PyDict_SetItem(out_dict, path_obj, default_entry);
        Py_DECREF(path_obj);
        if (rc < 0) return NULL;
    } else if (stamp_walk(obj, prefix, plen, skip_set, default_entry, out_dict) < 0) {
        return NULL;
    }
    Py_RETURN_NONE;
}

/* ============================================================================
 * 2. Fast C Uncoupled One-Rotation Build Evaluator (for optimize_build)
 * ============================================================================ */

#define DMG_PHYS 0
#define DMG_MAGIC 1
#define DMG_TRUE 2

/* Passive bit flags (must match fast_eval.py) */
#define PF_RABADON       (1u << 0)
#define PF_ACTUALIZER    (1u << 1)
#define PF_SHADOWFLAME   (1u << 2)
#define PF_STORMSURGE    (1u << 3)
#define PF_MALIGNANCE    (1u << 4)
#define PF_LUDENS        (1u << 5)
#define PF_LIANDRY       (1u << 6)
#define PF_BLACKFIRE     (1u << 7)
#define PF_RIFTMAKER     (1u << 8)
#define PF_HORIZON       (1u << 9)
#define PF_SHOJIN        (1u << 10)
#define PF_BLOODLETTER   (1u << 11)
#define PF_BLACK_CLEAVER (1u << 12)
#define PF_GUNBLADE      (1u << 13)
#define PF_ROCKETBELT    (1u << 14)
#define PF_HYDRA_ACTIVE  (1u << 15)
#define PF_IMMOLATE      (1u << 16)
#define PF_ZEKE          (1u << 17)
#define PF_ZAZZAK        (1u << 18)
#define PF_MURAMANA      (1u << 19)
#define PF_ECLIPSE       (1u << 20)
#define PF_BASTION       (1u << 21)
#define PF_UNENDING      (1u << 22)
#define PF_VOLTAIC       (1u << 23)
#define PF_COLLECTOR     (1u << 24)
#define PF_ABYSSAL       (1u << 25)
#define PF_WARMOG        (1u << 26)
#define PF_UNCOMPILABLE  (1u << 31)

typedef struct {
    int can_compile;
    unsigned int flags;
    /* Flat stats */
    double ad, ap, hp, mana, armor, mr, ah, as_pct, crit, lethality;
    double armor_pen_pct, flat_mpen, mpen_pct, mana_regen_pct;
    /* Stat conversions */
    double ap_mult;             /* Rabadon 0.3 */
    double bmana_to_ap;         /* Seraph 0.02, Archangel 0.01 */
    double bhp_to_ap;           /* Riftmaker 0.02 */
    double mmana_to_ad;         /* Muramana/Manamune 0.02 */
    double bhp_to_ad;           /* Bloodmail */
    double base_ad_to_ad;       /* Sterak */
    double bmana_to_hp;         /* Fimbulwinter / Winter's Approach */
    double item_bhp_mult;       /* Warmog's 0.12 */
    double flat_bonus_ap;       /* Staff of Flowing Water / RoA */
    double flat_bonus_hp;       /* RoA */
    double flat_bonus_mana;     /* RoA */
    double ap_per_mr_unit;      /* Dawncore */
    double mr_unit_thresh;      /* Dawncore */
    double blackfire_ap_amp;    /* 0.04 */
    double whole_total_amp;     /* Data-driven WHOLE_TOTAL bonus fraction (Liandry/Riftmaker/Shojin/LDR) */
    /* Passive parameters */
    double p1, p2, p3, p4;
    int gold;
    int is_complete;
} ItemDesc;

typedef struct {
    int slot_idx;      /* 0=P, 1=Q, 2=W, 3=E, 4=R */
    int dmg_type;      /* 0=phys, 1=magic, 2=true */
    int is_ult;
    int is_ability;
    int hit_count;     /* number of discrete events emitted */
    double time;
    double base;
    double c_ap;
    double c_ad;
    double c_bad;
    double c_hp;
    double c_bhp;
    double c_mana;
    double c_bmana;
    double c_armor;
    double c_mr;
    double c_leth;
    double c_crit;
} AbilityPartDesc;

typedef struct {
    int level;
    int is_melee;
    int takes_item_mana;
    double hp_to_ad_conv;       /* Pyke bonus HP -> bonus AD conversion ratio */
    double fight_duration;
    double target_hp;
    double target_armor;
    double target_mr;
    /* Champion unrounded base stats at level */
    double base_ad, base_ap, base_hp, base_mana, base_armor, base_mr;
    double base_ah, base_as_pct, base_crit, base_leth, base_mpen, base_mana_regen_pct;
    double base_armor_pen_pct, base_mpen_pct;
    /* Ability parts in exact cast/event order */
    int n_parts;
    AbilityPartDesc *parts;
    int n_cast_slots;           /* number of distinct ability slots in rotation */
    int muramana_procs;         /* exact count of damaging ability procs */
    int damaging_ability_hits;  /* distinct damaging ability hits (for Eclipse >= 2 gate) */
    int r_cast_instances;       /* R cast_instances */
    int has_ult;
    int has_hard_cc;
    double dot_tail;
    /* Item catalog */
    int n_items;
    ItemDesc *items;
} OneRotCtx;

static void ctx_destructor(PyObject *cap) {
    OneRotCtx *ctx = (OneRotCtx *)PyCapsule_GetPointer(cap, "OneRotCtx");
    if (ctx) {
        free(ctx->parts);
        free(ctx->items);
        free(ctx);
    }
}

static inline double eff_resist(double base_res, double flat_red, double pct_red, double pct_pen, double flat_pen) {
    double r = base_res - flat_red;
    if (r > 0.0) {
        r *= (1.0 - pct_red);
        r *= (1.0 - pct_pen);
        r -= flat_pen;
        if (r < 0.0) r = 0.0;
    }
    return r;
}

static inline double resist_mult(double eff_res) {
    return (eff_res >= 0.0) ? (100.0 / (100.0 + eff_res)) : (2.0 - 100.0 / (100.0 - eff_res));
}

typedef struct {
    double time;
    double order_value;
    double raw;
    double dmg;
    int dmg_type;
    int phase;       /* 0=ability, 1=auto, 2=effect, 3=amplifier */
    int seq;
    int is_ability;
    int is_ult;
    int is_malignance;
    int is_liandry;
    int is_amp_eligible;
    int is_horizon_trigger;
    int is_shojin_eligible;
    int is_actualizer_eligible;
} SimEvent;

/* Stack-backed growable event buffer: zero heap allocation for <= 128 events, never overflows. */
#define EV_STACK_CAP 128
typedef struct {
    SimEvent *data;
    int len;
    int cap;
    SimEvent stack[EV_STACK_CAP];
} EventVec;

static inline void ev_init(EventVec *v) {
    v->data = v->stack;
    v->len = 0;
    v->cap = EV_STACK_CAP;
}

static inline void ev_free(EventVec *v) {
    if (v->data != v->stack) {
        free(v->data);
    }
}

static int ev_push(EventVec *v, SimEvent ev) {
    if (v->len >= v->cap) {
        int new_cap = v->cap * 2;
        if (new_cap < v->cap || new_cap > 65536) return -1;
        SimEvent *next;
        if (v->data == v->stack) {
            next = (SimEvent *)malloc((size_t)new_cap * sizeof(SimEvent));
            if (!next) return -1;
            memcpy(next, v->stack, (size_t)v->len * sizeof(SimEvent));
        } else {
            next = (SimEvent *)realloc(v->data, (size_t)new_cap * sizeof(SimEvent));
            if (!next) return -1;
        }
        v->data = next;
        v->cap = new_cap;
    }
    ev.seq = v->len;
    v->data[v->len++] = ev;
    return 0;
}

/* Exact fast evaluation of one build (given array of item indices) */
static double eval_one_rot_internal(const OneRotCtx *ctx, const int *idxs, int n_sel, int *out_ok) {
    double ad_bonus = 0.0, ap = ctx->base_ap, hp_bonus = 0.0, mana_bonus = 0.0;
    double armor_bonus = 0.0, mr_bonus = 0.0, ah = ctx->base_ah;
    double crit = ctx->base_crit;
    double leth = ctx->base_leth, flat_mpen = ctx->base_mpen;
    double mana_regen_pct = ctx->base_mana_regen_pct;
    double armor_pen_rem = 1.0 - ctx->base_armor_pen_pct;
    double mpen_rem = 1.0 - ctx->base_mpen_pct;

    unsigned int flags = 0;
    double ap_mult = 0.0;
    double bmana_to_ap = 0.0, bhp_to_ap = 0.0, mmana_to_ad = 0.0, bhp_to_ad = 0.0;
    double base_ad_to_ad = 0.0, bmana_to_hp = 0.0, item_bhp_mult = 0.0;
    double ap_per_mr_unit = 0.0, mr_unit_thresh = 100.0;
    double blackfire_ap_amp = 0.0;
    double whole_total_amp = 0.0;

    /* Passive params collected */
    double act_base = 0.0, act_per100 = 0.0;
    double sf_mult = 1.2, sf_thresh = 0.4;
    double ss_base = 0.0, ss_ap = 0.0, ss_thresh = 0.25;
    double mal_base = 0.0, mal_ap = 0.0, mal_mr_red = 0.0, mal_dur = 3.0;
    double lud_base = 0.0, lud_ap = 0.0, lud_mult = 2.0;
    double lia_hp_tot = 0.0, lia_dur = 3.0;
    double bft_base = 0.0, bft_ap = 0.0, bft_dur = 3.0;
    double hor_amp = 0.1;
    double blc_per = 0.075; int blc_max = 4;
    double bc_per = 0.06; int bc_max = 5;
    double gun_base = 0.0, gun_ap = 0.0;
    double rkt_base = 0.0, rkt_ap = 0.0;
    double hyd_ad_ratio = 0.0;
    double imm_base = 0.0, imm_bhp = 0.0;
    double zeke_base = 0.0, zeke_dur = 5.0;
    double zaz_base = 0.0, zaz_ap = 0.0, zaz_hp = 0.0;
    double mura_ratio = 0.0;
    double ecl_hp_ratio = 0.0;
    double bast_base = 0.0, bast_leth = 0.0;
    double unend_bhp = 0.0;
    double volt_hp_ratio = 0.0, volt_cap = 200.0, volt_leth = 0.0;
    double abyssal_amp = 0.0;

    for (int i = 0; i < n_sel; i++) {
        int id = idxs[i];
        if (id < 0 || id >= ctx->n_items) { *out_ok = 0; return 0.0; }
        const ItemDesc *it = &ctx->items[id];
        if (!it->can_compile) { *out_ok = 0; return 0.0; }
        ad_bonus += it->ad;
        ap += it->ap + it->flat_bonus_ap;
        hp_bonus += it->hp + it->flat_bonus_hp;
        if (ctx->takes_item_mana) {
            mana_bonus += it->mana + it->flat_bonus_mana;
            mana_regen_pct += it->mana_regen_pct;
        }
        armor_bonus += it->armor;
        mr_bonus += it->mr;
        ah += it->ah;
        crit += it->crit;
        leth += it->lethality;
        flat_mpen += it->flat_mpen;
        if (it->armor_pen_pct > 0.0) armor_pen_rem *= (1.0 - it->armor_pen_pct);
        if (it->mpen_pct > 0.0) mpen_rem *= (1.0 - it->mpen_pct);

        ap_mult += it->ap_mult;
        bmana_to_ap += it->bmana_to_ap;
        bhp_to_ap += it->bhp_to_ap;
        mmana_to_ad += it->mmana_to_ad;
        bhp_to_ad += it->bhp_to_ad;
        base_ad_to_ad += it->base_ad_to_ad;
        bmana_to_hp += it->bmana_to_hp;
        item_bhp_mult += it->item_bhp_mult;
        if (it->ap_per_mr_unit > 0.0) { ap_per_mr_unit = it->ap_per_mr_unit; mr_unit_thresh = it->mr_unit_thresh; }
        if (it->blackfire_ap_amp > 0.0) blackfire_ap_amp += it->blackfire_ap_amp;
        whole_total_amp += it->whole_total_amp;

        unsigned int f = it->flags;
        flags |= f;
        if (f & PF_ACTUALIZER)   { act_base = it->p1; act_per100 = it->p2; }
        if (f & PF_SHADOWFLAME)  { sf_mult = it->p1; sf_thresh = it->p2; }
        if (f & PF_STORMSURGE)   { ss_base = it->p1; ss_ap = it->p2; ss_thresh = it->p3; }
        if (f & PF_MALIGNANCE)   { mal_base = it->p1; mal_ap = it->p2; mal_mr_red = it->p3; mal_dur = it->p4; }
        if (f & PF_LUDENS)       { lud_base = it->p1; lud_ap = it->p2; lud_mult = it->p3; }
        if (f & PF_LIANDRY)      { lia_hp_tot = it->p1; lia_dur = it->p4; }
        if (f & PF_BLACKFIRE)    { bft_base = it->p1; bft_ap = it->p2; bft_dur = it->p3; }
        if (f & PF_HORIZON)      { hor_amp = it->p1; }
        if (f & PF_BLOODLETTER)  { blc_per = it->p1; blc_max = (int)it->p2; }
        if (f & PF_BLACK_CLEAVER){ bc_per = it->p1; }
        if (f & PF_GUNBLADE)     { gun_base = it->p1; gun_ap = it->p2; }
        if (f & PF_ROCKETBELT)   { rkt_base = it->p1; rkt_ap = it->p2; }
        if (f & PF_HYDRA_ACTIVE) { hyd_ad_ratio += it->p1; }
        if (f & PF_IMMOLATE)     { imm_base += it->p1; imm_bhp += it->p2; }
        if (f & PF_ZEKE)         { zeke_base = it->p1; zeke_dur = it->p2; }
        if (f & PF_ZAZZAK)       { zaz_base = it->p1; zaz_ap = it->p2; zaz_hp = it->p3; }
        if (f & PF_MURAMANA)     { mura_ratio = it->p1; }
        if (f & PF_ECLIPSE)      { ecl_hp_ratio = it->p1; }
        if (f & PF_BASTION)      { bast_base = it->p1; bast_leth = it->p2; }
        if (f & PF_UNENDING)     { unend_bhp = it->p1; }
        if (f & PF_VOLTAIC)      { volt_hp_ratio = it->p1; volt_cap = it->p2; volt_leth = it->p3; }
        if (f & PF_ABYSSAL)      { abyssal_amp += it->p1; }
    }

    /* Stat conversions & exact banker's rounding (matching stats.py:131-222) */
    double pool_bonus_mana = ctx->takes_item_mana ? mana_bonus : 0.0;
    double total_mana_raw = ctx->base_mana + pool_bonus_mana;
    double eff_bhp_raw = (hp_bonus + (bmana_to_hp > 0.0 ? bmana_to_hp * pool_bonus_mana : 0.0)) * (1.0 + item_bhp_mult);

    if (bmana_to_ap > 0.0) ap += bmana_to_ap * pool_bonus_mana;
    if (bhp_to_ap > 0.0) ap += bhp_to_ap * eff_bhp_raw;
    if (ap_per_mr_unit > 0.0 && mr_unit_thresh > 0.0) {
        ap += (mana_regen_pct / mr_unit_thresh) * ap_per_mr_unit;
    }
    if (mmana_to_ad > 0.0) ad_bonus += mmana_to_ad * total_mana_raw;
    if (bhp_to_ad > 0.0) ad_bonus += bhp_to_ad * eff_bhp_raw;
    if (base_ad_to_ad > 0.0) ad_bonus += base_ad_to_ad * ctx->base_ad;

    /* Champion HP -> AD conversion (Pyke) */
    if (ctx->hp_to_ad_conv > 0.0) {
        ad_bonus += eff_bhp_raw * ctx->hp_to_ad_conv;
        eff_bhp_raw = 0.0;
    }

    double max_hp = nearbyint(ctx->base_hp + eff_bhp_raw);
    double r_hp_bonus = nearbyint(eff_bhp_raw);
    double max_mana = nearbyint(total_mana_raw);
    double r_mana_bonus = nearbyint(pool_bonus_mana);

    /* Rabadon + Blackfire AP % increase (additive, matching stats.py) */
    if (ap_mult > 0.0 || blackfire_ap_amp > 0.0) ap *= (1.0 + ap_mult + blackfire_ap_amp);
    ap = nearbyint(ap);
    double total_ad = nearbyint(ctx->base_ad + ad_bonus);
    double r_ad_bonus = nearbyint(ad_bonus);
    double armor = nearbyint(ctx->base_armor + armor_bonus);
    double mr = nearbyint(ctx->base_mr + mr_bonus);

    double armor_pen_pct = 1.0 - armor_pen_rem;
    double mpen_pct = 1.0 - mpen_rem;
    double magic_amp = 1.0 + abyssal_amp;

    /* Opening physical resistance (Black Cleaver Cesaro average reduction applies across all physical events) */
    double ar_pct_red = (flags & PF_BLACK_CLEAVER) ? bc_per : 0.0;
    double base_phys_eff = eff_resist(ctx->target_armor, 0.0, ar_pct_red, armor_pen_pct, leth);
    double base_phys_m = resist_mult(base_phys_eff);

    /* Actualizer ability multiplier */
    double ability_amp = 1.0;
    if (flags & PF_ACTUALIZER) {
        ability_amp = 1.0 + act_base + act_per100 * (r_mana_bonus / 100.0);
    }

    EventVec evs;
    ev_init(&evs);
    double total_dmg = 0.0;
    double stormsurge_window_dmg = 0.0;
    double first_ability_dmg = 0.0;
    int first_ability_recorded = 0;
    int first_ability_slot = -1;
    int first_ability_mixed = 0;
    int blc_stacks = 0;
    int mal_active = 0;

    /* 1. Ability parts */
    for (int i = 0; i < ctx->n_parts; i++) {
        const AbilityPartDesc *p = &ctx->parts[i];
        /* Malignance activates on R cast even if R itself deals 0 damage (e.g., Aatrox R). */
        if ((flags & PF_MALIGNANCE) && p->is_ult) {
            mal_active = 1;
        }
        /* Bloodletter accrues per magic/mixed slot in cast_order even when raw == 0 (ability_rotation.py:263). */
        if ((flags & PF_BLOODLETTER) && p->dmg_type == DMG_MAGIC && p->is_ability && blc_stacks < blc_max) {
            blc_stacks++;
        }
        double raw = p->base + p->c_ap * ap + p->c_ad * total_ad + p->c_bad * r_ad_bonus
                   + p->c_hp * max_hp + p->c_bhp * r_hp_bonus
                   + p->c_mana * max_mana + p->c_bmana * r_mana_bonus
                   + p->c_armor * armor + p->c_mr * mr + p->c_leth * leth + p->c_crit * crit;
        if (raw <= 0.0) continue;
        double raw_amped = raw * ability_amp;

        double mr_flat_red = (mal_active && (flags & PF_MALIGNANCE)) ? mal_mr_red : 0.0;

        for (int h = 0; h < p->hit_count; h++) {
            double mr_pct_red = (flags & PF_BLOODLETTER) ? (blc_stacks * blc_per) : 0.0;
            double m = (p->dmg_type == DMG_TRUE) ? 1.0
                     : (p->dmg_type == DMG_PHYS)
                       ? base_phys_m
                       : resist_mult(eff_resist(ctx->target_mr, mr_flat_red, mr_pct_red, mpen_pct, flat_mpen)) * magic_amp;
            double d = raw_amped * m;
            if (ev_push(&evs, (SimEvent){
                .time = p->time, .order_value = (double)evs.len, .raw = raw_amped, .dmg = d, .dmg_type = p->dmg_type,
                .phase = 0, .seq = 0, .is_ability = p->is_ability, .is_ult = p->is_ult,
                .is_malignance = 0, .is_liandry = 0, .is_amp_eligible = 1,
                .is_horizon_trigger = (!first_ability_recorded && h == 0), .is_shojin_eligible = p->is_ability,
                .is_actualizer_eligible = 1
            }) < 0) {
                ev_free(&evs);
                *out_ok = 0;
                return 0.0;
            }
            total_dmg += d;
            stormsurge_window_dmg += d;
            if (!first_ability_recorded) {
                first_ability_dmg = d;
                first_ability_slot = p->slot_idx;
                first_ability_recorded = 1;
            } else if (p->slot_idx == first_ability_slot && !first_ability_mixed && h == 0) {
                /* Multi-damage-type first slot (ability_rotation.py:343-344 uses un-amped first_part_damage). */
                first_ability_mixed = 1;
                if (ability_amp > 0.0) first_ability_dmg /= ability_amp;
            }
        }
    }
    if ((flags & PF_MALIGNANCE) && ctx->has_ult) {
        mal_active = 1;
    }

    /* Post-ability effective MR / Armor */
    double post_mr_flat_red = (mal_active && (flags & PF_MALIGNANCE)) ? mal_mr_red : 0.0;
    double post_mr_pct_red = (flags & PF_BLOODLETTER) ? (blc_stacks * blc_per) : 0.0;
    double post_mag_m = resist_mult(eff_resist(ctx->target_mr, post_mr_flat_red, post_mr_pct_red, mpen_pct, flat_mpen)) * magic_amp;
    double post_ar_pct_red = ar_pct_red;
    double post_phys_m = base_phys_m;

    /* 2. Shaped charge (Bastionbreaker) */
    if (flags & PF_BASTION) {
        double raw = bast_base + bast_leth * leth;
        double d = raw;
        if (ev_push(&evs, (SimEvent){ .time=0.0, .order_value=(double)evs.len, .raw=raw, .dmg=d, .dmg_type=DMG_TRUE, .phase=2, .is_amp_eligible=1 }) < 0) {
            ev_free(&evs); *out_ok = 0; return 0.0;
        }
        total_dmg += d;
        stormsurge_window_dmg += d;
    }

    /* 3. Burns (Liandry's, Blackfire Torch) matching exact burns.py effective_burn_time */
    int r_extra = (ctx->has_ult && ctx->r_cast_instances > 1) ? (ctx->r_cast_instances - 1) : 0;
    double cast_spread = (double)(ctx->n_cast_slots - 1 + r_extra) * 0.5;
    double dot_refresh_end = cast_spread + ctx->dot_tail;
    if (ctx->has_ult) {
        double r_start = cast_spread - (double)r_extra * 0.5;
        if ((flags & PF_MALIGNANCE) && (r_start + mal_dur > dot_refresh_end)) dot_refresh_end = r_start + mal_dur;
        if ((flags & PF_ZEKE) && (r_start + zeke_dur > dot_refresh_end)) dot_refresh_end = r_start + zeke_dur;
    }
    for (int bi = 0; bi < n_sel; bi++) {
        const ItemDesc *bit = &ctx->items[idxs[bi]];
        if (bit->flags & PF_LIANDRY) {
            double eff_t = dot_refresh_end + lia_dur;
            double raw_burn = lia_hp_tot * ctx->target_hp;
            if (eff_t > lia_dur) raw_burn *= (eff_t / lia_dur);
            double tot_d = raw_burn * post_mag_m;
            int n_ticks = (int)floor(eff_t / 0.5 + 1e-9);
            if (n_ticks < 1) n_ticks = 1;
            double tick_d = tot_d / (double)n_ticks;
            for (int t = 1; t <= n_ticks; t++) {
                if (ev_push(&evs, (SimEvent){ .time=0.5 * t, .order_value=(double)evs.len, .raw=raw_burn/n_ticks, .dmg=tick_d, .dmg_type=DMG_MAGIC, .phase=2, .is_liandry=1, .is_amp_eligible=1 }) < 0) {
                    ev_free(&evs); *out_ok = 0; return 0.0;
                }
            }
            total_dmg += tot_d;
            stormsurge_window_dmg += tot_d;
        }
        if (bit->flags & PF_BLACKFIRE) {
            double eff_t = dot_refresh_end + bft_dur;
            double raw_burn = bft_base + bft_ap * ap;
            if (eff_t > bft_dur) raw_burn *= (eff_t / bft_dur);
            double tot_d = raw_burn * post_mag_m;
            int n_ticks = (int)floor(eff_t / 0.5 + 1e-9);
            if (n_ticks < 1) n_ticks = 1;
            double tick_d = tot_d / (double)n_ticks;
            for (int t = 1; t <= n_ticks; t++) {
                if (ev_push(&evs, (SimEvent){ .time=0.5 * t, .order_value=(double)evs.len, .raw=raw_burn/n_ticks, .dmg=tick_d, .dmg_type=DMG_MAGIC, .phase=2, .is_amp_eligible=1 }) < 0) {
                    ev_free(&evs); *out_ok = 0; return 0.0;
                }
            }
            total_dmg += tot_d;
            stormsurge_window_dmg += tot_d;
        }
    }
    if (flags & PF_IMMOLATE) {
        double tick_raw = imm_base + imm_bhp * r_hp_bonus;
        int ticks = (int)floor(ctx->fight_duration);
        for (int t = 1; t <= ticks; t++) {
            double d = tick_raw * post_mag_m;
            if (ev_push(&evs, (SimEvent){ .time=(double)t, .order_value=(double)evs.len, .raw=tick_raw, .dmg=d, .dmg_type=DMG_MAGIC, .phase=2, .is_amp_eligible=1 }) < 0) {
                ev_free(&evs); *out_ok = 0; return 0.0;
            }
            total_dmg += d;
            stormsurge_window_dmg += d;
        }
    }
    if (flags & PF_UNENDING) {
        double raw = unend_bhp * r_hp_bonus;
        double d = raw * post_mag_m;
        if (ev_push(&evs, (SimEvent){ .time=0.0, .order_value=(double)evs.len, .raw=raw, .dmg=d, .dmg_type=DMG_MAGIC, .phase=2, .is_amp_eligible=1 }) < 0) {
            ev_free(&evs); *out_ok = 0; return 0.0;
        }
        total_dmg += d;
        stormsurge_window_dmg += d;
    }

    /* 4. Item Procs (Luden's, Zaz'Zak's, Stormsurge) */
    if (flags & PF_LUDENS) {
        double raw = (lud_base + lud_ap * ap) * lud_mult;
        double d = raw * post_mag_m;
        if (ev_push(&evs, (SimEvent){ .time=0.0, .order_value=0.0, .raw=raw, .dmg=d, .dmg_type=DMG_MAGIC, .phase=2, .is_amp_eligible=1 }) < 0) {
            ev_free(&evs); *out_ok = 0; return 0.0;
        }
        total_dmg += d;
        stormsurge_window_dmg += d;
    }
    if (flags & PF_ZAZZAK) {
        double raw = (zaz_base + zaz_ap * ap + zaz_hp * ctx->target_hp) * ability_amp;
        double d = raw * post_mag_m;
        if (ev_push(&evs, (SimEvent){ .time=0.0, .order_value=0.0, .raw=raw, .dmg=d, .dmg_type=DMG_MAGIC, .phase=2, .is_amp_eligible=1 }) < 0) {
            ev_free(&evs); *out_ok = 0; return 0.0;
        }
        total_dmg += d;
        stormsurge_window_dmg += d;
    }
    /* Stormsurge sliding-window threshold check matching proc_triggers.py:_damage_threshold_trigger_time */
    if (flags & PF_STORMSURGE) {
        double ss_threshold = ss_thresh * ctx->target_hp;
        double ss_window = 2.5;
        int n_ev = evs.len;
        int stack_ord[EV_STACK_CAP];
        int *ord = (n_ev <= EV_STACK_CAP) ? stack_ord : (int *)malloc((size_t)n_ev * sizeof(int));
        if (!ord) { ev_free(&evs); *out_ok = 0; return 0.0; }
        for (int i = 0; i < n_ev; i++) ord[i] = i;
        for (int i = 1; i < n_ev; i++) {
            int k = ord[i], j = i - 1;
            while (j >= 0) {
                const SimEvent *a = &evs.data[ord[j]], *b = &evs.data[k];
                if (a->time > b->time || (a->time == b->time && (a->order_value > b->order_value || (a->order_value == b->order_value && (a->phase > b->phase || (a->phase == b->phase && a->seq > b->seq)))))) {
                    ord[j + 1] = ord[j]; j--;
                } else break;
            }
            ord[j + 1] = k;
        }
        double wsum = 0.0;
        int wstart = 0;
        int triggered = 0;
        double trig_time = 0.0;
        for (int i = 0; i < n_ev; i++) {
            double et = evs.data[ord[i]].time;
            wsum += evs.data[ord[i]].dmg;
            while (evs.data[ord[wstart]].time < et - ss_window - 1e-9) {
                wsum -= evs.data[ord[wstart]].dmg;
                wstart++;
            }
            if (wsum + 1e-6 >= ss_threshold) {
                triggered = 1;
                trig_time = et;
                break;
            }
        }
        if (ord != stack_ord) free(ord);
        if (triggered) {
            double raw = (ss_base + ss_ap * ap) * ability_amp;
            double d = raw * post_mag_m;
            if (ev_push(&evs, (SimEvent){ .time=trig_time, .order_value=(double)evs.len, .raw=raw, .dmg=d, .dmg_type=DMG_MAGIC, .phase=2, .is_amp_eligible=1 }) < 0) {
                ev_free(&evs); *out_ok = 0; return 0.0;
            }
            total_dmg += d;
        }
    }

    /* 5. Ultimate procs (Malignance, Zeke's) matching exact ultimate_procs.py */
    double r_dash_spread = (double)r_extra * 0.5;
    if ((flags & PF_MALIGNANCE) && ctx->has_ult) {
        double tot_raw = (mal_base + mal_ap * ap) * ((r_dash_spread + mal_dur) / mal_dur);
        double d = tot_raw * post_mag_m;
        if (ev_push(&evs, (SimEvent){ .time=0.0, .order_value=(double)evs.len, .raw=tot_raw, .dmg=d, .dmg_type=DMG_MAGIC, .phase=2, .is_malignance=1, .is_amp_eligible=1 }) < 0) {
            ev_free(&evs); *out_ok = 0; return 0.0;
        }
        total_dmg += d;
    }
    if ((flags & PF_ZEKE) && ctx->has_ult) {
        double tot_raw = zeke_base * ((r_dash_spread + zeke_dur) / zeke_dur);
        double d = tot_raw * post_mag_m;
        if (ev_push(&evs, (SimEvent){ .time=0.0, .order_value=(double)evs.len, .raw=tot_raw, .dmg=d, .dmg_type=DMG_MAGIC, .phase=2, .is_amp_eligible=1 }) < 0) {
            ev_free(&evs); *out_ok = 0; return 0.0;
        }
        total_dmg += d;
    }

    /* 6. Actives (Gunblade, Rocketbelt, Hydras) */
    if (flags & PF_GUNBLADE) {
        double raw = gun_base + gun_ap * ap;
        double d = raw * post_mag_m;
        if (ev_push(&evs, (SimEvent){ .time=0.0, .order_value=(double)evs.len, .raw=raw, .dmg=d, .dmg_type=DMG_MAGIC, .phase=2, .is_amp_eligible=1 }) < 0) {
            ev_free(&evs); *out_ok = 0; return 0.0;
        }
        total_dmg += d;
    }
    if (flags & PF_ROCKETBELT) {
        double raw = rkt_base + rkt_ap * ap;
        double d = raw * post_mag_m;
        if (ev_push(&evs, (SimEvent){ .time=0.0, .order_value=(double)evs.len, .raw=raw, .dmg=d, .dmg_type=DMG_MAGIC, .phase=2, .is_amp_eligible=1 }) < 0) {
            ev_free(&evs); *out_ok = 0; return 0.0;
        }
        total_dmg += d;
    }
    if (flags & PF_HYDRA_ACTIVE) {
        double raw = hyd_ad_ratio * total_ad;
        double d = raw * post_phys_m;
        if (ev_push(&evs, (SimEvent){ .time=0.0, .order_value=(double)evs.len, .raw=raw, .dmg=d, .dmg_type=DMG_PHYS, .phase=2, .is_amp_eligible=1 }) < 0) {
            ev_free(&evs); *out_ok = 0; return 0.0;
        }
        total_dmg += d;
    }

    /* 7. Voltaic, Eclipse, Muramana */
    if (flags & PF_VOLTAIC) {
        double raw = volt_hp_ratio * ctx->target_hp;
        if (raw > volt_cap) raw = volt_cap;
        double vm = resist_mult(eff_resist(ctx->target_armor, 0.0, post_ar_pct_red, armor_pen_pct, leth + volt_leth));
        double d = raw * vm;
        if (ev_push(&evs, (SimEvent){ .time=0.0, .order_value=(double)evs.len, .raw=raw, .dmg=d, .dmg_type=DMG_PHYS, .phase=2, .is_amp_eligible=1 }) < 0) {
            ev_free(&evs); *out_ok = 0; return 0.0;
        }
        total_dmg += d;
    }
    if ((flags & PF_ECLIPSE) && ctx->damaging_ability_hits >= 2) {
        double raw = ecl_hp_ratio * ctx->target_hp;
        double d = raw * post_phys_m;
        if (ev_push(&evs, (SimEvent){ .time=0.0, .order_value=(double)evs.len, .raw=raw, .dmg=d, .dmg_type=DMG_PHYS, .phase=2, .is_amp_eligible=1 }) < 0) {
            ev_free(&evs); *out_ok = 0; return 0.0;
        }
        total_dmg += d;
    }
    if ((flags & PF_MURAMANA) && ctx->muramana_procs > 0) {
        double per_hit = mura_ratio * max_mana;
        double raw = per_hit * (double)ctx->muramana_procs;
        double d = raw * post_phys_m;
        if (ev_push(&evs, (SimEvent){ .time=0.0, .order_value=(double)evs.len, .raw=raw, .dmg=d, .dmg_type=DMG_PHYS, .phase=2, .is_amp_eligible=1 }) < 0) {
            ev_free(&evs); *out_ok = 0; return 0.0;
        }
        total_dmg += d;
    }

    /* 8. Shadowflame Cinderbloom ordered HP walk (heap-safe order array) */
    double sf_bonus = 0.0;
    if (flags & PF_SHADOWFLAME) {
        int n_ev = evs.len;
        int stack_order[EV_STACK_CAP];
        int *order = (n_ev <= EV_STACK_CAP) ? stack_order : (int *)malloc((size_t)n_ev * sizeof(int));
        if (!order) { ev_free(&evs); *out_ok = 0; return 0.0; }
        for (int i = 0; i < n_ev; i++) order[i] = i;
        for (int i = 1; i < n_ev; i++) {
            int k = order[i];
            int j = i - 1;
            while (j >= 0) {
                const SimEvent *a = &evs.data[order[j]];
                const SimEvent *b = &evs.data[k];
                if (a->time > b->time || (a->time == b->time && (a->order_value > b->order_value || (a->order_value == b->order_value && (a->phase > b->phase || (a->phase == b->phase && a->seq > b->seq)))))) {
                    order[j + 1] = order[j];
                    j--;
                } else break;
            }
            order[j + 1] = k;
        }
        double cur_hp = ctx->target_hp;
        double thresh_hp = sf_thresh * ctx->target_hp;
        for (int i = 0; i < n_ev; i++) {
            const SimEvent *e = &evs.data[order[i]];
            double d = e->dmg;
            if ((e->dmg_type == DMG_MAGIC || e->dmg_type == DMG_TRUE) && cur_hp < thresh_hp) {
                double bonus = d * (sf_mult - 1.0);
                sf_bonus += bonus;
                d += bonus;
            }
            cur_hp -= d;
            if (cur_hp < 0.0) cur_hp = 0.0;
        }
        if (order != stack_order) free(order);
        total_dmg += sf_bonus;
    }

    /* 9. Post-walk amplifiers matching fight/after/amplifiers.py exact order:
     *    (a) WHOLE_TOTAL amps (Liandry, Riftmaker, Shojin, LDR) apply ADDITIVELY together first
     *    (b) HYPERSHOT (Horizon Focus) applies AFTER WHOLE_TOTAL on (total_dmg - first_ability_dmg) */
    if (whole_total_amp > 0.0) {
        total_dmg += total_dmg * whole_total_amp;
    }
    if ((flags & PF_HORIZON) && first_ability_recorded) {
        double eligible = total_dmg - first_ability_dmg;
        if (eligible > 0.0) {
            total_dmg += eligible * hor_amp;
        }
    }

    ev_free(&evs);
    *out_ok = 1;
    return total_dmg;
}

static PyObject *py_create_one_rot_ctx(PyObject *self, PyObject *args) {
    PyObject *cfg_tuple, *parts_obj, *items_obj;
    if (!PyArg_ParseTuple(args, "OOO", &cfg_tuple, &parts_obj, &items_obj)) return NULL;

    PyObject *parts_seq = PySequence_Fast(parts_obj, "parts must be a sequence");
    if (!parts_seq) return NULL;
    PyObject *items_seq = PySequence_Fast(items_obj, "items must be a sequence");
    if (!items_seq) {
        Py_DECREF(parts_seq);
        return NULL;
    }

    OneRotCtx *ctx = (OneRotCtx *)calloc(1, sizeof(OneRotCtx));
    if (!ctx) {
        Py_DECREF(parts_seq);
        Py_DECREF(items_seq);
        return PyErr_NoMemory();
    }

    if (!PyArg_ParseTuple(
            cfg_tuple, "iiidddddddddddddddddddiiiiiid",
            &ctx->level, &ctx->is_melee, &ctx->takes_item_mana, &ctx->hp_to_ad_conv,
            &ctx->fight_duration,
            &ctx->target_hp, &ctx->target_armor, &ctx->target_mr,
            &ctx->base_ad, &ctx->base_ap, &ctx->base_hp, &ctx->base_mana,
            &ctx->base_armor, &ctx->base_mr, &ctx->base_ah, &ctx->base_as_pct,
            &ctx->base_crit, &ctx->base_leth, &ctx->base_mpen, &ctx->base_mana_regen_pct,
            &ctx->base_armor_pen_pct, &ctx->base_mpen_pct,
            &ctx->n_cast_slots, &ctx->muramana_procs, &ctx->damaging_ability_hits,
            &ctx->r_cast_instances, &ctx->has_ult, &ctx->has_hard_cc, &ctx->dot_tail)) {
        free(ctx);
        Py_DECREF(parts_seq);
        Py_DECREF(items_seq);
        return NULL;
    }

    Py_ssize_t np = PySequence_Fast_GET_SIZE(parts_seq);
    if (np < 0 || np > 512) {
        free(ctx);
        Py_DECREF(parts_seq);
        Py_DECREF(items_seq);
        PyErr_SetString(PyExc_ValueError, "invalid part count");
        return NULL;
    }
    ctx->n_parts = (int)np;
    ctx->parts = (AbilityPartDesc *)calloc((size_t)(np > 0 ? np : 1), sizeof(AbilityPartDesc));
    if (!ctx->parts) {
        free(ctx);
        Py_DECREF(parts_seq);
        Py_DECREF(items_seq);
        return PyErr_NoMemory();
    }
    PyObject **p_items = PySequence_Fast_ITEMS(parts_seq);
    for (Py_ssize_t i = 0; i < np; i++) {
        AbilityPartDesc *p = &ctx->parts[i];
        if (!PyArg_ParseTuple(
                p_items[i], "iiiiiddddddddddddd",
                &p->slot_idx, &p->dmg_type, &p->is_ult, &p->is_ability, &p->hit_count,
                &p->time, &p->base, &p->c_ap, &p->c_ad, &p->c_bad,
                &p->c_hp, &p->c_bhp, &p->c_mana, &p->c_bmana,
                &p->c_armor, &p->c_mr, &p->c_leth, &p->c_crit)) {
            free(ctx->parts);
            free(ctx);
            Py_DECREF(parts_seq);
            Py_DECREF(items_seq);
            return NULL;
        }
        if (p->hit_count < 0 || p->hit_count > 1000) {
            free(ctx->parts);
            free(ctx);
            Py_DECREF(parts_seq);
            Py_DECREF(items_seq);
            PyErr_SetString(PyExc_ValueError, "invalid hit_count");
            return NULL;
        }
    }

    Py_ssize_t ni = PySequence_Fast_GET_SIZE(items_seq);
    if (ni < 0) {
        free(ctx->parts);
        free(ctx);
        Py_DECREF(parts_seq);
        Py_DECREF(items_seq);
        return NULL;
    }
    ctx->n_items = (int)ni;
    ctx->items = (ItemDesc *)calloc((size_t)(ni > 0 ? ni : 1), sizeof(ItemDesc));
    if (!ctx->items) {
        free(ctx->parts);
        free(ctx);
        Py_DECREF(parts_seq);
        Py_DECREF(items_seq);
        return PyErr_NoMemory();
    }
    PyObject **it_items = PySequence_Fast_ITEMS(items_seq);
    for (Py_ssize_t i = 0; i < ni; i++) {
        ItemDesc *it = &ctx->items[i];
        if (!PyArg_ParseTuple(
                it_items[i], "iIdddddddddddddddddddddddddddddddddii",
                &it->can_compile, &it->flags,
                &it->ad, &it->ap, &it->hp, &it->mana, &it->armor, &it->mr,
                &it->ah, &it->as_pct, &it->crit, &it->lethality,
                &it->armor_pen_pct, &it->flat_mpen, &it->mpen_pct, &it->mana_regen_pct,
                &it->ap_mult, &it->bmana_to_ap, &it->bhp_to_ap, &it->mmana_to_ad,
                &it->bhp_to_ad, &it->base_ad_to_ad, &it->bmana_to_hp, &it->item_bhp_mult,
                &it->flat_bonus_ap, &it->flat_bonus_hp, &it->flat_bonus_mana,
                &it->ap_per_mr_unit, &it->mr_unit_thresh, &it->blackfire_ap_amp,
                &it->whole_total_amp,
                &it->p1, &it->p2, &it->p3, &it->p4,
                &it->gold, &it->is_complete)) {
            free(ctx->parts);
            free(ctx->items);
            free(ctx);
            Py_DECREF(parts_seq);
            Py_DECREF(items_seq);
            return NULL;
        }
    }

    Py_DECREF(parts_seq);
    Py_DECREF(items_seq);
    return PyCapsule_New(ctx, "OneRotCtx", ctx_destructor);
}

static PyObject *py_eval_one_rot(PyObject *self, PyObject *args) {
    PyObject *cap, *idx_obj;
    if (!PyArg_ParseTuple(args, "OO", &cap, &idx_obj)) return NULL;
    const OneRotCtx *ctx = (const OneRotCtx *)PyCapsule_GetPointer(cap, "OneRotCtx");
    if (!ctx) return NULL;
    PyObject *idx_seq = PySequence_Fast(idx_obj, "indices must be a sequence");
    if (!idx_seq) return NULL;
    Py_ssize_t n = PySequence_Fast_GET_SIZE(idx_seq);
    if (n > 16) {
        Py_DECREF(idx_seq);
        Py_RETURN_NONE;
    }
    int idxs[16];
    PyObject **items = PySequence_Fast_ITEMS(idx_seq);
    for (Py_ssize_t i = 0; i < n; i++) {
        long v = PyLong_AsLong(items[i]);
        if (v == -1 && PyErr_Occurred()) {
            Py_DECREF(idx_seq);
            return NULL;
        }
        idxs[i] = (int)v;
    }
    Py_DECREF(idx_seq);
    int ok = 0;
    double score = eval_one_rot_internal(ctx, idxs, (int)n, &ok);
    if (!ok) Py_RETURN_NONE;
    return PyFloat_FromDouble(score);
}

static PyMethodDef FastKernelMethods[] = {
    {"stamp_dispositions", py_stamp_dispositions, METH_VARARGS, "Fast C disposition stamper."},
    {"create_one_rot_ctx", py_create_one_rot_ctx, METH_VARARGS, "Create compiled OneRotCtx."},
    {"eval_one_rot", py_eval_one_rot, METH_VARARGS, "Evaluate one-rotation build in C."},
    {NULL, NULL, 0, NULL}
};

static struct PyModuleDef fastkernelmodule = {
    PyModuleDef_HEAD_INIT,
    "_fast_kernel",
    "Native C accelerator kernels for League Combat Calculator.",
    -1,
    FastKernelMethods
};

PyMODINIT_FUNC PyInit__fast_kernel(void) {
    return PyModule_Create(&fastkernelmodule);
}
