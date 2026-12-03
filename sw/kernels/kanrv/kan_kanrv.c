/* KAN inference with the KAN-RV custom instructions (Phase 3).
 *
 * Instructions are emitted with the assembler's .insn directive (custom-0,
 * R-type), so the stock binutils build is used unchanged; see
 * docs/isa-spec.md. kan_setup() loads the model tables into the unit once;
 * kan_infer() is then one kan.bas per input and one kan.edge per edge per
 * layer, plus one kan.node per output.
 */
#include "kan.h"
#include "kan_model.h"
#include "kanrv.h"
#include "prof.h"

void kan_setup(void)
{
    for (int i = 0; i < KANRV_N_TAB; i++)
        kan_wtab(kanrv_tab_addr[i], kanrv_tab_data[i]);
}

void kan_infer(const int32_t *x_in, int32_t *y_out)
{
    int32_t buf_a[KAN_MAX_WIDTH], buf_b[KAN_MAX_WIDTH];
    const int32_t *x = x_in;
    int32_t *y = buf_a;

    for (int l = 0; l < KAN_DEPTH; l++) {
        const kan_layer_t *L = &kan_layers[l];
        const int32_t inp0 = kanrv_bases[3 * l], edge0 = kanrv_bases[3 * l + 1];
        const int32_t node0 = kanrv_bases[3 * l + 2];
        const int od = L->out_dim;
        int32_t s[KAN_MAX_WIDTH];
        for (int o = 0; o < od; o++) s[o] = 0;
        for (int i = 0; i < L->in_dim; i++) {
            PROF_BEGIN();
            (void)kan_bas(x[i], inp0 + i);
            PROF_END(R_BASIS);
            const int32_t e0 = edge0 + i * od;
            for (int o = 0; o < od; o++) s[o] = kan_edge(s[o], e0 + o);
            PROF_END(R_MAC);
        }
        PROF_BEGIN();
        for (int o = 0; o < od; o++) y[o] = kan_node(s[o], node0 + o);
        PROF_END(R_NODE);
        x = y;
        y = (y == buf_a) ? buf_b : buf_a;
    }
    for (int o = 0; o < KAN_OUT_DIM; o++) y_out[o] = x[o];
}
