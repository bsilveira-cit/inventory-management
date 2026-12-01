<template>
  <div class="reports">
    <div class="page-header">
      <h2>{{ t("reports.title") }}</h2>
      <p>{{ t("reports.description") }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t("reports.loading") }}</div>
    <div v-else-if="error" class="error load-error" role="alert">
      <span>{{ t("reports.loadFailed") }}</span>
      <button type="button" class="retry-button" @click="loadData">
        {{ t("reports.retry") }}
      </button>
    </div>
    <div v-else-if="isEmpty" class="card empty-state">
      {{ t("reports.empty") }}
    </div>
    <div v-else>
      <!-- Quarterly Performance -->
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t("reports.quarterly.title") }}</h3>
        </div>
        <div class="table-container">
          <table>
            <thead>
              <tr>
                <th>{{ t("reports.quarterly.quarter") }}</th>
                <th>{{ t("reports.quarterly.totalOrders") }}</th>
                <th>{{ t("reports.quarterly.totalRevenue") }}</th>
                <th>{{ t("reports.quarterly.avgOrderValue") }}</th>
                <th>{{ t("reports.quarterly.fulfillmentRate") }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="q in quarterlyData" :key="q.quarter">
                <td>
                  <strong>{{ formatQuarter(q.quarter) }}</strong>
                </td>
                <td>{{ q.total_orders }}</td>
                <td>{{ formatMoney(q.total_revenue) }}</td>
                <td>{{ formatMoney(q.avg_order_value) }}</td>
                <td>
                  <span
                    :class="['badge', getFulfillmentClass(q.fulfillment_rate)]"
                  >
                    {{ q.fulfillment_rate }}%
                  </span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- Monthly Trends Chart -->
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t("reports.trend.title") }}</h3>
        </div>
        <div class="trend-chart">
          <div class="y-axis" aria-hidden="true">
            <span
              v-for="tick in axisTicks"
              :key="tick.value"
              class="y-label"
              :style="{ bottom: tick.position + '%' }"
              >{{ tick.label }}</span
            >
          </div>
          <div class="plot">
            <div
              v-for="tick in axisTicks"
              :key="tick.value"
              class="gridline"
              :style="{ bottom: tick.position + '%' }"
            ></div>
            <div class="columns bars">
              <!-- The tooltip sits on the full-height column so that short and
                   zero-revenue months can still be hovered -->
              <div
                v-for="month in chartBars"
                :key="month.month"
                class="column bar-column"
                :title="month.tooltip"
                role="img"
                :aria-label="month.tooltip"
              >
                <div class="bar" :style="{ height: month.height + '%' }"></div>
              </div>
            </div>
          </div>
          <div class="columns x-axis" aria-hidden="true">
            <!-- Month and year are stacked so twelve labels fit at narrow widths -->
            <div
              v-for="month in chartBars"
              :key="month.month"
              class="column x-label"
            >
              <span>{{ month.monthName }}</span>
              <span>{{ month.yearName }}</span>
            </div>
          </div>
        </div>
      </div>

      <!-- Month-over-Month Comparison -->
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t("reports.monthly.title") }}</h3>
        </div>
        <div class="table-container">
          <table>
            <thead>
              <tr>
                <th>{{ t("reports.monthly.month") }}</th>
                <th>{{ t("reports.monthly.orders") }}</th>
                <th>{{ t("reports.monthly.revenue") }}</th>
                <th>{{ t("reports.monthly.change") }}</th>
                <th>{{ t("reports.monthly.growthRate") }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="month in monthRows" :key="month.month">
                <td>
                  <strong>{{ month.label }}</strong>
                </td>
                <td>{{ month.order_count }}</td>
                <td>{{ formatMoney(month.revenue) }}</td>
                <td>
                  <span :class="month.changeClass">{{ month.changeText }}</span>
                </td>
                <td>
                  <span :class="month.changeClass">{{ month.growthText }}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- Summary Stats -->
      <div class="stats-grid">
        <div class="stat-card">
          <div class="stat-label">{{ t("reports.stats.totalRevenue") }}</div>
          <div class="stat-value">{{ formatMoney(totalRevenue) }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">
            {{ t("reports.stats.avgMonthlyRevenue") }}
          </div>
          <div class="stat-value">{{ formatMoney(avgMonthlyRevenue) }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t("reports.stats.totalOrders") }}</div>
          <div class="stat-value">{{ totalOrders }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t("reports.stats.bestQuarter") }}</div>
          <div class="stat-value">{{ bestQuarter }}</div>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, computed, watch, onMounted } from "vue";
import { api } from "../api";
import { useFilters } from "../composables/useFilters";
import { useI18n } from "../composables/useI18n";
import { formatCurrencyWithDecimals, convertAmount } from "../utils/currency";

const MONTH_KEYS = [
  "jan",
  "feb",
  "mar",
  "apr",
  "may",
  "jun",
  "jul",
  "aug",
  "sep",
  "oct",
  "nov",
  "dec",
];
// Number of gridline intervals the y-axis aims for
const AXIS_INTERVALS = 4;

export default {
  name: "Reports",
  setup() {
    const { t, currentLocale, currentCurrency } = useI18n();
    const {
      selectedPeriod,
      selectedLocation,
      selectedCategory,
      selectedStatus,
      getCurrentFilters,
    } = useFilters();

    const loading = ref(true);
    // A flag rather than a message, so the text follows a language switch
    const error = ref(false);
    const quarterlyData = ref([]);
    const monthlyData = ref([]);

    // Incremented per load. Responses can arrive out of order when filters change
    // quickly, so only the most recent request is allowed to update the page
    let latestRequest = 0;

    const loadData = async () => {
      const request = ++latestRequest;
      loading.value = true;
      error.value = false;
      try {
        const filters = getCurrentFilters();
        const [quarterly, monthly] = await Promise.all([
          api.getQuarterlyReports(filters),
          api.getMonthlyTrends(filters),
        ]);
        if (request !== latestRequest) return;
        quarterlyData.value = quarterly;
        monthlyData.value = monthly;
      } catch (err) {
        if (request !== latestRequest) return;
        console.error("Failed to load reports:", err);
        error.value = true;
      } finally {
        // A stale request must not hide the spinner of the one still in flight
        if (request === latestRequest) loading.value = false;
      }
    };

    watch(
      [selectedPeriod, selectedLocation, selectedCategory, selectedStatus],
      loadData,
    );
    onMounted(loadData);

    const isEmpty = computed(
      () => !quarterlyData.value.length && !monthlyData.value.length,
    );

    // Amounts arrive in USD; converts for JPY and keeps cents for USD
    const formatMoney = (amount) =>
      formatCurrencyWithDecimals(amount, currentCurrency.value, 2);

    // "YYYY-MM" -> translated parts; unrecognised values are shown as received
    const monthParts = (value) => {
      const [year, month] = value.split("-");
      const key = MONTH_KEYS[Number(month) - 1];
      if (!key) return { monthName: value, yearName: "", label: value };
      const monthName = t(`months.${key}`);
      return {
        monthName,
        yearName: t("reports.yearLabel", { year }),
        label: t("reports.monthYear", { month: monthName, year }),
      };
    };

    // "Q1-2025" -> translated label
    const formatQuarter = (value) => {
      const match = /^Q([1-4])-(\d{4})$/.exec(value);
      return match
        ? t("reports.quarterLabel", { quarter: match[1], year: match[2] })
        : value;
    };

    const totalRevenue = computed(() =>
      monthlyData.value.reduce((sum, m) => sum + m.revenue, 0),
    );
    const totalOrders = computed(() =>
      monthlyData.value.reduce((sum, m) => sum + m.order_count, 0),
    );
    const avgMonthlyRevenue = computed(() =>
      monthlyData.value.length
        ? totalRevenue.value / monthlyData.value.length
        : 0,
    );

    const bestQuarter = computed(() => {
      const best = quarterlyData.value.reduce(
        (top, q) => (q.total_revenue > (top?.total_revenue ?? 0) ? q : top),
        null,
      );
      return best ? formatQuarter(best.quarter) : t("reports.notAvailable");
    });

    // Chart values are converted to the display currency before scaling, so that
    // the axis ticks are round numbers in yen as well as in dollars
    const maxRevenue = computed(() =>
      Math.max(
        0,
        ...monthlyData.value.map((m) =>
          convertAmount(m.revenue, currentCurrency.value),
        ),
      ),
    );

    // Rounds the tick spacing up to 1, 2, 2.5, 5 or 10 times a power of ten
    const axisStep = computed(() => {
      if (maxRevenue.value <= 0) return 1;
      const rough = maxRevenue.value / AXIS_INTERVALS;
      const magnitude = 10 ** Math.floor(Math.log10(rough));
      return [1, 2, 2.5, 5, 10].find((n) => n * magnitude >= rough) * magnitude;
    });

    // Top of the y-axis: the first tick at or above the largest value
    const axisMax = computed(
      () =>
        Math.max(1, Math.ceil(maxRevenue.value / axisStep.value)) *
        axisStep.value,
    );

    const axisTicks = computed(() => {
      // The symbol is prefixed by hand to match formatCurrencyWithDecimals
      // (Intl's ja-JP currency style can render a different, full-width yen sign)
      const symbol = currentCurrency.value === "JPY" ? "¥" : "$";
      const compact = new Intl.NumberFormat(
        currentLocale.value === "ja" ? "ja-JP" : "en-US",
        {
          notation: "compact",
          maximumFractionDigits: 2,
        },
      );
      const count = Math.round(axisMax.value / axisStep.value);
      return Array.from({ length: count + 1 }, (_, i) => {
        const value = i * axisStep.value;
        return {
          value,
          position: (i / count) * 100,
          label: symbol + compact.format(value),
        };
      });
    });

    const chartBars = computed(() =>
      monthlyData.value.map((m) => {
        const parts = monthParts(m.month);
        return {
          month: m.month,
          ...parts,
          height:
            (convertAmount(m.revenue, currentCurrency.value) / axisMax.value) *
            100,
          tooltip: t("reports.trend.tooltip", {
            month: parts.label,
            revenue: formatMoney(m.revenue),
          }),
        };
      }),
    );

    // Table rows with each month's change against the row before it
    const monthRows = computed(() =>
      monthlyData.value.map((m, i) => {
        const row = {
          ...m,
          label: monthParts(m.month).label,
          changeClass: "",
          changeText: "-",
          growthText: "-",
        };
        if (i === 0) return row;

        const previous = monthlyData.value[i - 1].revenue;
        // Round to cents so float error cannot show up as a tiny gain or loss
        const change = Math.round((m.revenue - previous) * 100) / 100;
        const sign = change > 0 ? "+" : change < 0 ? "-" : "";

        row.changeClass =
          change > 0 ? "positive-change" : change < 0 ? "negative-change" : "";
        // Format the absolute value so the sign lands before the currency symbol
        row.changeText = sign + formatMoney(Math.abs(change));

        if (previous === 0) {
          row.growthText = t("reports.notAvailable");
        } else {
          const rate = (change / previous) * 100;
          row.growthText = `${rate > 0 ? "+" : ""}${rate.toFixed(1)}%`;
        }
        return row;
      }),
    );

    const getFulfillmentClass = (rate) => {
      if (rate >= 90) return "success";
      if (rate >= 75) return "warning";
      return "danger";
    };

    return {
      t,
      loading,
      error,
      isEmpty,
      loadData,
      quarterlyData,
      monthRows,
      chartBars,
      axisTicks,
      totalRevenue,
      totalOrders,
      avgMonthlyRevenue,
      bestQuarter,
      formatMoney,
      formatQuarter,
      getFulfillmentClass,
    };
  },
};
</script>

<style scoped>
/* Cards, tables, badges and stat cards come from the global styles in App.vue */
.load-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
  flex-wrap: wrap;
}

.retry-button {
  padding: 0.5rem 1rem;
  background: var(--color-surface);
  border: 1px solid var(--color-border-strong);
  border-radius: 6px;
  color: var(--color-text-strong);
  font: inherit;
  font-weight: 600;
  cursor: pointer;
}

.retry-button:hover {
  background: var(--color-surface-subtle);
}

.empty-state {
  text-align: center;
  padding: 3rem;
  color: var(--color-text-muted);
}

/* Two columns (y-axis, plot) with the month labels in a second row under the plot.
   minmax(0, 1fr) lets the plot shrink instead of pushing out of the card */
.trend-chart {
  display: grid;
  grid-template-columns: 4.5rem minmax(0, 1fr);
  gap: 0.5rem;
  /* Room for the top tick label, which is centred on the top gridline */
  padding-top: 0.5rem;
}

.y-axis,
.plot {
  position: relative;
  height: 220px;
}

.y-label {
  position: absolute;
  right: 0;
  transform: translateY(50%);
  font-size: 0.75rem;
  line-height: 1;
  white-space: nowrap;
  color: var(--color-text-muted);
}

.gridline {
  position: absolute;
  left: 0;
  right: 0;
  border-top: 1px solid var(--color-border);
}

/* Bars and month labels share this layout so they stay aligned. Columns split the
   width evenly (any count fits) and are capped so a single bar is not stretched */
.columns {
  display: flex;
  justify-content: space-around;
}

.column {
  flex: 1 1 0;
  min-width: 0;
  max-width: 6rem;
}

.bars {
  position: absolute;
  inset: 0;
}

.bar-column {
  display: flex;
  align-items: flex-end;
  justify-content: center;
}

.bar {
  width: 70%;
  max-width: 48px;
  background: linear-gradient(to top, #3b82f6, #60a5fa);
  border-radius: 4px 4px 0 0;
  transition: height 0.3s ease;
}

.bar-column:hover .bar {
  background: linear-gradient(to top, #2563eb, #3b82f6);
}

.x-axis {
  grid-column: 2;
}

.x-label {
  display: flex;
  flex-direction: column;
  align-items: center;
  font-size: 0.75rem;
  color: var(--color-text-muted);
  white-space: nowrap;
}

.positive-change {
  color: var(--color-text-success-alt);
  font-weight: 600;
}

.negative-change {
  color: var(--color-text-danger);
  font-weight: 600;
}
</style>
