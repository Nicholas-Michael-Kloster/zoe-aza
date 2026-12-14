#ifndef ZOE_EDGE_CORE_H
#define ZOE_EDGE_CORE_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Zero-heap fixed capacity limits (AUTOCON contract). */
#define AUTOCON_MAX_SCORES   8192u
#define AUTOCON_MAX_SESSIONS 512u

/* Constitutional invariants (non-clinical advisory research). */
#define ZOE_OPERATIONAL_METACOGNITION_VERIFIED 1
#define ZOE_ADVISORY_ONLY                      1
#define ZOE_CLINICAL_ACTION_AUTHORIZED         0
#define ZOE_CURE_CLAIM                         0
#define ZOE_WET_LAB_VALIDATION_REQUIRED        1
#define ZOE_SENTIENCE_CLAIMED                  0
#define ZOE_CLONE_CLAIMED                      0
#define ZOE_L5_AGI_QUALIFIED                   0

/* GAM-1 Bare-Metal Edge Core Lens IDs (EQ-08). */
typedef enum {
    ZOE_LENS_UNIFORM             = 0,
    ZOE_LENS_EARLY_NORMAL        = 1,
    ZOE_LENS_LUXURY_HIGH_BAR     = 2,
    ZOE_LENS_LATE_NORMAL         = 3,
    ZOE_LENS_BANDPASS_SMOOTHSTEP = 4
} zoe_edge_lens_t;

/* GAM-1 Whole-Body Rehabilitation Evaluation Input (EQ-12). */
typedef struct {
    double q_knee;
    double q_ankle;
    double q_hip;
    double q_arm;
    double success;              /* 0.0 or 1.0 */
    double duration_s;
    double t_ref_s;
    double comfort_fatigue_pain; /* c_cf in [0, 1] */
    double mtc_m;                /* Minimum Toe Clearance (meters); <= 0 => G_safety = 0 */
    int32_t joint_violation;     /* non-zero => 0.25x */
    int32_t postural_instability;/* non-zero => 0.30x */
    double torque_nm;            /* actuator torque (Nm) */
    double torque_limit_nm;      /* hip_exo_h1 default 60.0 Nm; exceeded => 0.80x */
    double p_control;            /* exoskeleton control quality in [0, 1] */
} zoe_gam1_input_t;

/* GAM-1 Output (strictly advisory_only=1, clinical_action_authorized=0). */
typedef struct {
    double q_seg;
    double r_task;
    double g_safety;
    double p_rehab;
    double p_exo_gait;
    int32_t advisory_only;
    int32_t clinical_action_authorized;
} zoe_gam1_output_t;

/* Exact Shewchuk-style compensated summation over double array. */
double zoe_fsum_f64(const double *values, size_t n);

/* W. J. Cody rational Chebyshev error function erf(x) and normal CDF. */
double zoe_erf_f64(double x);
double zoe_norm_cdf_f64(double x);

/* Accessible Volume A_tau(p) (strict p[i] > tau), normalized & adaptive variants. */
int32_t zoe_accessible_volume_f64(const double *probs, size_t n, double tau);
double  zoe_normalized_accessible_volume_f64(const double *probs, size_t n, double tau);
int32_t zoe_adaptive_accessible_volume_f64(const double *probs, size_t n, double alpha, double beta);

/* GAM-1 Bare-Metal Edge Lenses phi_edge(t) (EQ-08) via Cody erf + 16-pt Gauss-Legendre. */
double zoe_edge_lens_f64(double t, int32_t lens_id);

/* Exact sorted-knot Kloster quadrature Q_knot(Phi; p) (THM-12, zero heap). */
double zoe_kloster_knot_f64(const double *probs, size_t n, int32_t lens_id);

/* 1-Lipschitz L4 sharpness M_4^(1/4)(p) = ||p||_4 (THM-12). */
double zoe_m4_sharpness_f64(const double *probs, size_t n);

/* Closed-form Capped-Tsallis Bandpass KKT policy solver p*(x) (EQ-09).
 * Returns 0 on success, negative error code on invalid input. */
int32_t zoe_solve_bandpass_kkt_f64(
    const double *q,
    size_t n,
    double alpha,
    double lam,
    double tau_max,
    double *out_p,
    double *out_mu
);

/* GAM-1 non-compensatory whole-body rehab safety score (EQ-12).
 * Returns p_rehab in [0, 1] (or -1.0 on invalid input). */
double zoe_gam1_safety_score_f64(const zoe_gam1_input_t *in, zoe_gam1_output_t *out);

/* Zero-heap asymmetric INT8 dot product for Soroban Stage-1 ring buffer. */
int32_t zoe_int8_dot_i32(const int8_t *a, const int8_t *b, size_t dim);

#ifdef __cplusplus
}
#endif

#endif /* ZOE_EDGE_CORE_H */
