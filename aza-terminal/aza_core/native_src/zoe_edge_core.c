/*
 * Zoe Bare-Metal Edge Core (C99, zero heap allocation).
 * Organization: Nuclide Research (nuclide-research.com)
 * Constitutional Invariants:
 *   operational_metacognition_verified=True, advisory_only=True,
 *   clinical_action_authorized=False, cure_claim=False,
 *   wet_lab_validation_required=True, sentience_claimed=False,
 *   zoe_clone_claimed=False, l5_agi_qualified=False.
 * Epistemic Firewall: measurement != evidence != belief update != action.
 */

#include "zoe_edge_core.h"

#include <float.h>
#include <math.h>
#include <string.h>

static double zoe_clamp_f64(double x, double lo, double hi) {
    if (x < lo) return lo;
    if (x > hi) return hi;
    return x;
}

/* Exact Shewchuk adaptive expansion summation (stack-only, zero heap). */
double zoe_fsum_f64(const double *values, size_t n) {
    double partials[64];
    size_t n_partials = 0;

    if (!values || n == 0) {
        return 0.0;
    }

    for (size_t idx = 0; idx < n; ++idx) {
        double x = values[idx];
        if (!isfinite(x)) {
            return x;
        }
        size_t i = 0;
        for (size_t j = 0; j < n_partials; ++j) {
            double y = partials[j];
            if (fabs(x) < fabs(y)) {
                double tmp = x;
                x = y;
                y = tmp;
            }
            double hi = x + y;
            double lo = y - (hi - x);
            if (lo != 0.0) {
                partials[i++] = lo;
            }
            x = hi;
        }
        if (i < 64) {
            partials[i++] = x;
        } else {
            partials[63] += x;
        }
        n_partials = i;
    }

    double sum = 0.0;
    for (size_t k = 0; k < n_partials; ++k) {
        sum += partials[k];
    }
    return sum;
}

/* W. J. Cody (1969) rational Chebyshev approximation to erf(x). */
double zoe_erf_f64(double x) {
    static const double a[5] = {
        3.16112374387056560e00,
        1.13864154151050156e02,
        3.77485237685302021e02,
        3.20937758913846947e03,
        1.85777706184603153e-1
    };
    static const double b[4] = {
        2.36012909523441209e01,
        2.44024637934444173e02,
        1.28261652607737228e03,
        2.84423683343917062e03
    };
    static const double c[9] = {
        5.64188496988670089e-1,
        8.88314979438837594e00,
        6.61191906371416295e01,
        2.98635138197400131e02,
        8.81952221241769090e02,
        1.71204761263407058e03,
        2.05107837782607147e03,
        1.23033935479799725e03,
        2.15311535474403846e-8
    };
    static const double d[8] = {
        1.57449261107098347e01,
        1.17693950891312499e02,
        5.37181101862009858e02,
        1.62138957456669019e03,
        3.29079923573345963e03,
        4.36261909014324716e03,
        3.43936767414372164e03,
        1.23033935480374942e03
    };
    static const double p[6] = {
        3.05326634961232344e-1,
        3.60344899949804439e-1,
        1.25781726111229246e-1,
        1.60837851487422766e-2,
        6.58749161529837803e-4,
        1.63153871373020978e-2
    };
    static const double q[5] = {
        2.56852019228982242e00,
        1.87295284992346047e00,
        5.27905102951428412e-1,
        6.05183413124413191e-2,
        2.33520497626869185e-3
    };
    static const double sqrpi = 5.6418958354775628695e-1;

    if (isnan(x)) return x;
    double sign = (x < 0.0) ? -1.0 : 1.0;
    double y = fabs(x);

    if (y <= 0.46875) {
        double ysq = (y > 1.11e-16) ? (y * y) : 0.0;
        double xnum = a[4] * ysq;
        double xden = ysq;
        for (int i = 0; i < 3; ++i) {
            xnum = (xnum + a[i]) * ysq;
            xden = (xden + b[i]) * ysq;
        }
        double res = x * (xnum + a[3]) / (xden + b[3]);
        return res;
    } else if (y <= 4.0) {
        double xnum = c[8] * y;
        double xden = y;
        for (int i = 0; i < 7; ++i) {
            xnum = (xnum + c[i]) * y;
            xden = (xden + d[i]) * y;
        }
        double erfc_val = (xnum + c[7]) / (xden + d[7]);
        double ysq = floor(y * 16.0) / 16.0;
        double del = (y - ysq) * (y + ysq);
        erfc_val *= exp(-ysq * ysq) * exp(-del);
        double erf_abs = (0.5 - erfc_val) + 0.5;
        return sign * erf_abs;
    } else if (y < 26.543) {
        double ysq = 1.0 / (y * y);
        double xnum = p[5] * ysq;
        double xden = ysq;
        for (int i = 0; i < 4; ++i) {
            xnum = (xnum + p[i]) * ysq;
            xden = (xden + q[i]) * ysq;
        }
        double erfc_val = ysq * (xnum + p[4]) / (xden + q[4]);
        erfc_val = (sqrpi - erfc_val) / y;
        double ysq2 = floor(y * 16.0) / 16.0;
        double del = (y - ysq2) * (y + ysq2);
        erfc_val *= exp(-ysq2 * ysq2) * exp(-del);
        double erf_abs = (0.5 - erfc_val) + 0.5;
        return sign * erf_abs;
    } else {
        return sign * 1.0;
    }
}

double zoe_norm_cdf_f64(double x) {
    static const double inv_sqrt2 = 0.707106781186547524400844362104849039;
    return 0.5 * (1.0 + zoe_erf_f64(x * inv_sqrt2));
}

/* 16-point Gauss-Legendre nodes and weights on [-1, 1] (symmetric positive half). */
static const double GL16_X[8] = {
    0.0950125098376374401853193,
    0.2816035507792589132304605,
    0.4580167776572273863424194,
    0.6178762444026437484466718,
    0.7554044083550030338951012,
    0.8656312023878317438804679,
    0.9445750230732325760779884,
    0.9894009349916499325961542
};

static const double GL16_W[8] = {
    0.1894506104550684962853967,
    0.1826034150449235888667637,
    0.1691565193950025381893121,
    0.1495959888165767320815017,
    0.1246289712555338720524763,
    0.0951585116824927848099251,
    0.0622535239386478928628438,
    0.0271524594117540948517806
};

typedef double (*zoe_integrand_fn)(double u, double param);

static double zoe_gl16_integrate(double a, double b, zoe_integrand_fn fn, double param) {
    if (b <= a) return 0.0;
    double mid = 0.5 * (a + b);
    double half = 0.5 * (b - a);
    double terms[16];
    for (int i = 0; i < 8; ++i) {
        double dx = half * GL16_X[i];
        terms[2 * i]     = GL16_W[i] * fn(mid - dx, param);
        terms[2 * i + 1] = GL16_W[i] * fn(mid + dx, param);
    }
    return half * zoe_fsum_f64(terms, 16);
}

static double zoe_normal_lens_integrand(double u, double mu) {
    return zoe_norm_cdf_f64((u - mu) / 0.10);
}

static double zoe_smoothstep_integrand(double s, double unused) {
    (void)unused;
    double u = (s - 0.55) / 0.30;
    return u * u * (3.0 - 2.0 * u);
}

double zoe_edge_lens_f64(double t, int32_t lens_id) {
    if (!isfinite(t)) return 0.0;
    double x = zoe_clamp_f64(t, 0.0, 1.0);
    if (x <= 0.0) return 0.0;

    switch (lens_id) {
        case ZOE_LENS_UNIFORM:
            return x;
        case ZOE_LENS_EARLY_NORMAL: {
            double num = zoe_gl16_integrate(0.0, x, zoe_normal_lens_integrand, 0.70);
            double den = zoe_gl16_integrate(0.0, 1.0, zoe_normal_lens_integrand, 0.70);
            return (den > 0.0) ? (num / den) : x;
        }
        case ZOE_LENS_LUXURY_HIGH_BAR: {
            if (x <= 0.50) return 0.0;
            return pow((x - 0.50) / 0.50, 2.75);
        }
        case ZOE_LENS_LATE_NORMAL: {
            double num = zoe_gl16_integrate(0.0, x, zoe_normal_lens_integrand, 0.85);
            double den = zoe_gl16_integrate(0.0, 1.0, zoe_normal_lens_integrand, 0.85);
            return (den > 0.0) ? (num / den) : x;
        }
        case ZOE_LENS_BANDPASS_SMOOTHSTEP: {
            if (x <= 0.55) return 0.0;
            double b = (x < 0.85) ? x : 0.85;
            double num = zoe_gl16_integrate(0.55, b, zoe_smoothstep_integrand, 0.0);
            double den = zoe_gl16_integrate(0.55, 0.85, zoe_smoothstep_integrand, 0.0);
            return (den > 0.0) ? (num / den) : 0.0;
        }
        default:
            return x;
    }
}

int32_t zoe_accessible_volume_f64(const double *probs, size_t n, double tau) {
    if (!probs || n == 0 || !isfinite(tau) || tau < 0.0 || tau >= 1.0) {
        return -1;
    }
    int32_t count = 0;
    for (size_t i = 0; i < n; ++i) {
        if (!isfinite(probs[i]) || probs[i] < 0.0) {
            return -1;
        }
        if (probs[i] > tau) {
            ++count;
        }
    }
    return count;
}

double zoe_normalized_accessible_volume_f64(const double *probs, size_t n, double tau) {
    int32_t c = zoe_accessible_volume_f64(probs, n, tau);
    if (c < 0 || n == 0) return -1.0;
    return (double)c / (double)n;
}

int32_t zoe_adaptive_accessible_volume_f64(const double *probs, size_t n, double alpha, double beta) {
    if (!probs || n == 0 || !isfinite(alpha) || !isfinite(beta) || alpha < 0.0 || beta < 0.0) {
        return -1;
    }
    double p_max = 0.0;
    for (size_t i = 0; i < n; ++i) {
        if (!isfinite(probs[i]) || probs[i] < 0.0) return -1;
        if (probs[i] > p_max) p_max = probs[i];
    }
    double floor_val = alpha * p_max;
    if (beta > floor_val) floor_val = beta;
    int32_t count = 0;
    for (size_t i = 0; i < n; ++i) {
        if (probs[i] > floor_val) ++count;
    }
    return count;
}

/* In-place heapsort descending (zero heap allocation, O(n log n) worst-case). */
static void zoe_sort_desc_f64(double *arr, size_t n) {
    if (n < 2) return;
    /* Build min-heap so smallest elements move to end on pop -> descending order. */
    for (size_t start = n / 2; start > 0; --start) {
        size_t root = start - 1;
        for (;;) {
            size_t left = 2 * root + 1;
            if (left >= n) break;
            size_t smallest = root;
            if (arr[left] < arr[smallest]) smallest = left;
            if (left + 1 < n && arr[left + 1] < arr[smallest]) smallest = left + 1;
            if (smallest == root) break;
            double tmp = arr[root];
            arr[root] = arr[smallest];
            arr[smallest] = tmp;
            root = smallest;
        }
    }
    for (size_t end = n - 1; end > 0; --end) {
        double tmp = arr[0];
        arr[0] = arr[end];
        arr[end] = tmp;
        size_t root = 0;
        for (;;) {
            size_t left = 2 * root + 1;
            if (left >= end) break;
            size_t smallest = root;
            if (arr[left] < arr[smallest]) smallest = left;
            if (left + 1 < end && arr[left + 1] < arr[smallest]) smallest = left + 1;
            if (smallest == root) break;
            double t2 = arr[root];
            arr[root] = arr[smallest];
            arr[smallest] = t2;
            root = smallest;
        }
    }
}

double zoe_kloster_knot_f64(const double *probs, size_t n, int32_t lens_id) {
    double sorted[AUTOCON_MAX_SCORES];
    double terms[AUTOCON_MAX_SCORES];

    if (!probs || n == 0 || n > AUTOCON_MAX_SCORES) {
        return NAN;
    }
    for (size_t i = 0; i < n; ++i) {
        if (!isfinite(probs[i]) || probs[i] < 0.0) return NAN;
        sorted[i] = probs[i];
    }
    zoe_sort_desc_f64(sorted, n);

    for (size_t j = 0; j < n; ++j) {
        double hi = zoe_edge_lens_f64(sorted[j], lens_id);
        double lo = (j + 1 < n) ? zoe_edge_lens_f64(sorted[j + 1], lens_id) : 0.0;
        terms[j] = (double)(j + 1) * (hi - lo);
    }
    return zoe_fsum_f64(terms, n);
}

double zoe_m4_sharpness_f64(const double *probs, size_t n) {
    double terms[AUTOCON_MAX_SCORES];
    if (!probs || n == 0 || n > AUTOCON_MAX_SCORES) {
        return NAN;
    }
    for (size_t i = 0; i < n; ++i) {
        if (!isfinite(probs[i]) || probs[i] < 0.0) return NAN;
        double p2 = probs[i] * probs[i];
        terms[i] = p2 * p2;
    }
    double s = zoe_fsum_f64(terms, n);
    return (s <= 0.0) ? 0.0 : pow(s, 0.25);
}

/* Helper evaluating Bandpass KKT sum and derivative at dual mu (over shifted q). */
static void zoe_kkt_eval_shifted(
    const double *q_shift,
    size_t n,
    double alpha,
    double lam,
    double tau_max,
    double mu,
    double *out_p,
    double *out_sum,
    double *out_dsum
) {
    double terms[AUTOCON_MAX_SCORES];
    double dterms[AUTOCON_MAX_SCORES];
    double inv_am1 = 1.0 / (alpha - 1.0);
    double scale = (alpha - 1.0) / (alpha * lam);
    /* Threshold gap above which p*(x) saturates at tau_max. */
    double sat_gap = (alpha * lam / (alpha - 1.0)) * pow(tau_max, alpha - 1.0);

    for (size_t i = 0; i < n; ++i) {
        double gap = q_shift[i] - mu;
        if (gap <= 0.0) {
            terms[i] = 0.0;
            dterms[i] = 0.0;
            if (out_p) out_p[i] = 0.0;
        } else if (gap >= sat_gap) {
            terms[i] = tau_max;
            dterms[i] = 0.0;
            if (out_p) out_p[i] = tau_max;
        } else {
            double base = scale * gap;
            double val = pow(base, inv_am1);
            if (val > tau_max) val = tau_max;
            terms[i] = val;
            /* d/dmu [ (scale*(q-mu))^(1/(alpha-1)) ] = -(1/(alpha*lam)) * val^(2 - alpha) */
            double dval = -inv_am1 * scale * pow(base, inv_am1 - 1.0);
            dterms[i] = isfinite(dval) ? dval : 0.0;
            if (out_p) out_p[i] = val;
        }
    }
    *out_sum = zoe_fsum_f64(terms, n);
    if (out_dsum) {
        *out_dsum = zoe_fsum_f64(dterms, n);
    }
}

int32_t zoe_solve_bandpass_kkt_f64(
    const double *q,
    size_t n,
    double alpha,
    double lam,
    double tau_max,
    double *out_p,
    double *out_mu
) {
    double q_shift[AUTOCON_MAX_SCORES];

    if (!q || !out_p || n == 0 || n > AUTOCON_MAX_SCORES) {
        return -1;
    }
    if (!isfinite(alpha) || alpha <= 1.0) return -2;
    if (!isfinite(lam) || lam <= 0.0) return -3;
    if (!isfinite(tau_max) || tau_max <= 0.0 || tau_max > 1.0) return -4;
    if ((double)n * tau_max + 1e-12 < 1.0) return -5;

    double q_max = q[0];
    double q_min = q[0];
    for (size_t i = 0; i < n; ++i) {
        if (!isfinite(q[i])) return -6;
        if (q[i] > q_max) q_max = q[i];
        if (q[i] < q_min) q_min = q[i];
    }
    for (size_t i = 0; i < n; ++i) {
        q_shift[i] = q[i] - q_max;
    }

    /* Degenerate boundary: n * tau_max == 1.0 => every item is capped at tau_max. */
    if (fabs((double)n * tau_max - 1.0) <= 1e-12) {
        double sat_gap = (alpha * lam / (alpha - 1.0)) * pow(tau_max, alpha - 1.0);
        for (size_t i = 0; i < n; ++i) out_p[i] = tau_max;
        if (out_mu) *out_mu = q_min - sat_gap;
        return 0;
    }

    double sat_gap = (alpha * lam / (alpha - 1.0)) * pow(tau_max, alpha - 1.0);
    double lo = (q_min - q_max) - sat_gap - 1.0;
    double hi = 0.0; /* sum(0.0) == 0.0 <= 1.0 */

    /* Ensure lo strictly brackets sum(lo) >= 1.0. */
    double s_lo = 0.0, s_hi = 0.0;
    zoe_kkt_eval_shifted(q_shift, n, alpha, lam, tau_max, lo, NULL, &s_lo, NULL);
    for (int expand = 0; expand < 64 && s_lo < 1.0; ++expand) {
        lo -= (sat_gap + 1.0) * 2.0;
        zoe_kkt_eval_shifted(q_shift, n, alpha, lam, tau_max, lo, NULL, &s_lo, NULL);
    }
    zoe_kkt_eval_shifted(q_shift, n, alpha, lam, tau_max, hi, NULL, &s_hi, NULL);

    double best_mu = 0.5 * (lo + hi);
    double best_err = DBL_MAX;

    /* Exact dual bisection with flat-plateau early lock (handles integral 1/tau_max). */
    for (int iter = 0; iter < 120; ++iter) {
        double mid = 0.5 * (lo + hi);
        double s_mid = 0.0;
        zoe_kkt_eval_shifted(q_shift, n, alpha, lam, tau_max, mid, NULL, &s_mid, NULL);
        double err = fabs(s_mid - 1.0);
        if (err < best_err) {
            best_err = err;
            best_mu = mid;
        }
        if (err <= 1e-15) {
            best_mu = mid;
            break;
        }
        if (s_mid > 1.0) {
            lo = mid;
        } else {
            hi = mid;
        }
        if (fabs(hi - lo) <= 1e-15 * (1.0 + fabs(mid))) {
            break;
        }
    }

    /* Safeguarded damped Newton refinement when off flat plateau. */
    double mu = best_mu;
    for (int n_iter = 0; n_iter < 12; ++n_iter) {
        double s_val = 0.0, ds_val = 0.0;
        zoe_kkt_eval_shifted(q_shift, n, alpha, lam, tau_max, mu, NULL, &s_val, &ds_val);
        double err = fabs(s_val - 1.0);
        if (err <= 1e-15) break;
        if (fabs(ds_val) <= 1e-18) break;
        double step = (s_val - 1.0) / ds_val;
        double cand = mu - step;
        if (!isfinite(cand) || cand <= lo || cand >= hi) {
            cand = mu - 0.5 * step;
        }
        if (isfinite(cand) && cand > lo && cand < hi) {
            double s_cand = 0.0;
            zoe_kkt_eval_shifted(q_shift, n, alpha, lam, tau_max, cand, NULL, &s_cand, NULL);
            if (fabs(s_cand - 1.0) < err) {
                mu = cand;
                if (s_cand > 1.0) lo = cand;
                else hi = cand;
                continue;
            }
        }
        break;
    }

    double final_sum = 0.0;
    zoe_kkt_eval_shifted(q_shift, n, alpha, lam, tau_max, mu, out_p, &final_sum, NULL);
    if (out_mu) {
        *out_mu = mu + q_max;
    }
    return 0;
}

double zoe_gam1_safety_score_f64(const zoe_gam1_input_t *in, zoe_gam1_output_t *out) {
    if (!in) return -1.0;

    double q_knee  = zoe_clamp_f64(in->q_knee,  0.0, 1.0);
    double q_ankle = zoe_clamp_f64(in->q_ankle, 0.0, 1.0);
    double q_hip   = zoe_clamp_f64(in->q_hip,   0.0, 1.0);
    double q_arm   = zoe_clamp_f64(in->q_arm,   0.0, 1.0);
    double q_seg   = 0.25 * (q_knee + q_ankle + q_hip + q_arm);

    double succ = zoe_clamp_f64(in->success, 0.0, 1.0);
    double overtime = in->duration_s - in->t_ref_s;
    if (overtime < 0.0) overtime = 0.0;
    double r_task = 0.5 * succ + 0.5 * exp(-overtime / 6.0);

    double c_cf = zoe_clamp_f64(in->comfort_fatigue_pain, 0.0, 1.0);
    double t_lim = (in->torque_limit_nm > 0.0) ? in->torque_limit_nm : 60.0;

    /* Non-compensatory safety multiplier G_safety (EQ-12). */
    double g_safety = 1.0;
    if (in->mtc_m <= 0.0) {
        g_safety = 0.0;
    } else {
        if (in->joint_violation)      g_safety *= 0.25;
        if (in->postural_instability) g_safety *= 0.30;
        if (fabs(in->torque_nm) >= t_lim) g_safety *= 0.80;
    }

    double raw = (0.60 * q_seg + 0.25 * r_task + 0.15 * c_cf) * g_safety;
    double p_rehab = zoe_clamp_f64(raw, 0.0, 1.0);
    double p_ctrl  = zoe_clamp_f64(in->p_control, 0.0, 1.0);
    double p_exo   = zoe_clamp_f64(0.45 * p_ctrl + 0.55 * p_rehab, 0.0, 1.0);

    if (out) {
        out->q_seg = q_seg;
        out->r_task = r_task;
        out->g_safety = g_safety;
        out->p_rehab = p_rehab;
        out->p_exo_gait = p_exo;
        out->advisory_only = ZOE_ADVISORY_ONLY;
        out->clinical_action_authorized = ZOE_CLINICAL_ACTION_AUTHORIZED;
    }
    return p_rehab;
}

int32_t zoe_int8_dot_i32(const int8_t *a, const int8_t *b, size_t dim) {
    if (!a || !b) return 0;
    int32_t acc = 0;
    for (size_t i = 0; i < dim; ++i) {
        acc += (int32_t)a[i] * (int32_t)b[i];
    }
    return acc;
}
