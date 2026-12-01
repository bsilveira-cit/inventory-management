<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div v-if="initializing" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="initFailed" class="error">{{ t('restocking.loadFailed') }}</div>
    <div v-else>
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.budget') }}</h3>
          <span class="budget-value">{{ money(budget, 0) }}</span>
        </div>
        <!-- Locked while submitting so the order and the screen cannot drift apart -->
        <input
          v-model.number="budget"
          type="range"
          class="budget-slider"
          min="0"
          :max="sliderMax"
          :step="sliderStep"
          :disabled="submitting"
          :aria-label="t('restocking.budget')"
        />
        <div class="slider-scale">
          <span>{{ money(0, 0) }}</span>
          <span>{{ money(sliderMax, 0) }}</span>
        </div>
        <p class="hint">{{ t('restocking.fullRestockCost', { amount: money(fullRestockCost) }) }}</p>
      </div>

      <div v-if="loadFailed" class="error">{{ t('restocking.loadFailed') }}</div>

      <div class="stats-grid" :class="{ stale: loading }">
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.totalCost') }}</div>
          <div class="stat-value">{{ recommendation ? money(recommendation.total_cost) : '-' }}</div>
        </div>
        <div class="stat-card success">
          <div class="stat-label">{{ t('restocking.remainingBudget') }}</div>
          <div class="stat-value">{{ recommendation ? money(recommendation.remaining_budget) : '-' }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.orderLeadTime') }}</div>
          <div class="stat-value">{{ orderLeadTime === null ? '-' : t('restocking.daysValue', { days: orderLeadTime }) }}</div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.recommendations') }} ({{ items.length }})</h3>
          <span v-if="loading" class="hint">{{ t('restocking.updating') }}</span>
        </div>

        <div v-if="items.length" class="table-container" :class="{ stale: loading }">
          <table>
            <thead>
              <tr>
                <th>{{ t('restocking.table.item') }}</th>
                <th>{{ t('restocking.table.sku') }}</th>
                <th>{{ t('restocking.table.trend') }}</th>
                <th>{{ t('restocking.table.demandGap') }}</th>
                <th>{{ t('restocking.table.quantity') }}</th>
                <th>{{ t('restocking.table.unitCost') }}</th>
                <th>{{ t('restocking.table.lineTotal') }}</th>
                <th>{{ t('restocking.table.leadTime') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in items" :key="item.item_sku">
                <td>{{ translateProductName(item.item_name) }}</td>
                <td><strong>{{ item.item_sku }}</strong></td>
                <td>
                  <span :class="['badge', item.trend]">{{ t(`trends.${item.trend}`) }}</span>
                </td>
                <td>{{ item.demand_gap.toLocaleString() }}</td>
                <td>
                  <strong>{{ item.quantity.toLocaleString() }}</strong>
                  <!-- Partial fill: the budget covers only part of the demand gap -->
                  <span v-if="item.quantity < item.demand_gap" class="badge warning partial-badge">
                    {{ t('restocking.partial', { quantity: item.quantity, gap: item.demand_gap }) }}
                  </span>
                </td>
                <td>{{ money(item.unit_cost) }}</td>
                <td><strong>{{ money(item.line_total) }}</strong></td>
                <td>{{ t('restocking.daysValue', { days: item.lead_time_days }) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-else-if="!loading && !loadFailed" class="hint">{{ t('restocking.noItems') }}</p>

        <div class="order-actions">
          <button type="button" class="place-order" :disabled="!canPlaceOrder" @click="placeOrder">
            {{ submitting ? t('restocking.placingOrder') : t('restocking.placeOrder') }}
          </button>
        </div>

        <div v-if="placedOrder" class="success-message" role="status">
          {{ t('restocking.orderPlaced', { orderNumber: placedOrder.order_number }) }}
          <router-link to="/orders">{{ t('restocking.viewOrders') }}</router-link>
        </div>
        <div v-if="submitFailed" class="error" role="alert">{{ t('restocking.orderFailed') }}</div>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'
import { formatCurrency, formatCurrencyWithDecimals } from '../utils/currency'

const DEBOUNCE_MS = 250

export default {
  name: 'Restocking',
  setup() {
    const { t, currentCurrency, translateProductName } = useI18n()

    const initializing = ref(true)
    const initFailed = ref(false)
    const fullRestockCost = ref(0)
    // Budget is always held in USD; only the display is converted
    const budget = ref(0)
    const sliderMax = ref(0)
    const sliderStep = ref(1)

    const recommendation = ref(null)
    const loading = ref(false)
    const loadFailed = ref(false)

    const submitting = ref(false)
    const submitFailed = ref(false)
    const placedOrder = ref(null)

    let debounceTimer = null
    // Only the response matching the latest sequence number is applied
    let requestSequence = 0

    const items = computed(() => recommendation.value?.items ?? [])

    // The order arrives complete, so the slowest item sets the lead time
    const orderLeadTime = computed(() => {
      if (!items.value.length) return null
      return Math.max(...items.value.map(item => item.lead_time_days))
    })

    // placedOrder stays set until the budget changes, which blocks duplicate submits
    const canPlaceOrder = computed(() =>
      !loading.value && !submitting.value && !placedOrder.value && items.value.length > 0
    )

    // USD unit costs have cents; formatCurrencyWithDecimals ignores decimals for JPY
    const money = (amount, decimals = 2) => {
      return decimals === 0
        ? formatCurrency(amount, currentCurrency.value)
        : formatCurrencyWithDecimals(amount, currentCurrency.value, decimals)
    }

    const fetchRecommendation = async (sequence) => {
      try {
        const result = await api.getRestockingRecommendations(budget.value)
        if (sequence !== requestSequence) return
        recommendation.value = result
      } catch (err) {
        if (sequence !== requestSequence) return
        console.error('Failed to load restocking recommendations:', err)
        // Drop the old result so an outdated list can never be ordered
        recommendation.value = null
        loadFailed.value = true
      }
      loading.value = false
    }

    watch(budget, () => {
      placedOrder.value = null
      submitFailed.value = false
      loadFailed.value = false
      // Mark stale immediately (not after the debounce) and invalidate in-flight requests
      loading.value = true
      const sequence = ++requestSequence
      clearTimeout(debounceTimer)
      debounceTimer = setTimeout(() => fetchRecommendation(sequence), DEBOUNCE_MS)
    })

    const initialize = async () => {
      try {
        // A zero budget buys nothing but reports the cost of a full restock
        const empty = await api.getRestockingRecommendations(0)
        fullRestockCost.value = empty.full_restock_cost
        recommendation.value = empty

        if (empty.full_restock_cost > 0) {
          // Step is one order of magnitude below the total, e.g. 100 for 6,720
          sliderStep.value = Math.max(1, 10 ** (Math.floor(Math.log10(empty.full_restock_cost)) - 1))
          sliderMax.value = Math.ceil(empty.full_restock_cost / sliderStep.value) * sliderStep.value
          // Default to about half, aligned to the step; the watcher loads it
          budget.value = Math.round(sliderMax.value / 2 / sliderStep.value) * sliderStep.value
        }
      } catch (err) {
        console.error('Failed to load restocking data:', err)
        initFailed.value = true
      } finally {
        initializing.value = false
      }
    }

    const placeOrder = async () => {
      if (!canPlaceOrder.value) return
      submitting.value = true
      submitFailed.value = false
      try {
        placedOrder.value = await api.createRestockingOrder(budget.value)
      } catch (err) {
        console.error('Failed to place restocking order:', err)
        submitFailed.value = true
      } finally {
        submitting.value = false
      }
    }

    onMounted(initialize)

    onBeforeUnmount(() => {
      clearTimeout(debounceTimer)
      requestSequence++
    })

    return {
      t,
      translateProductName,
      initializing,
      initFailed,
      fullRestockCost,
      budget,
      sliderMax,
      sliderStep,
      recommendation,
      items,
      loading,
      loadFailed,
      orderLeadTime,
      submitting,
      submitFailed,
      placedOrder,
      canPlaceOrder,
      money,
      placeOrder
    }
  }
}
</script>

<style scoped>
.budget-value {
  font-size: 1.5rem;
  font-weight: 700;
  color: var(--color-text-strong);
}

.budget-slider {
  width: 100%;
  accent-color: #2563eb;
  cursor: pointer;
}

.slider-scale {
  display: flex;
  justify-content: space-between;
  font-size: 0.813rem;
  color: var(--color-text-muted);
}

.hint {
  margin-top: 0.5rem;
  font-size: 0.875rem;
  color: var(--color-text-muted);
}

.stale {
  opacity: 0.5;
}

.partial-badge {
  margin-left: 0.5rem;
}

.order-actions {
  display: flex;
  justify-content: flex-end;
  margin-top: 1rem;
}

.place-order {
  padding: 0.625rem 1.25rem;
  background: #2563eb;
  color: white;
  border: none;
  border-radius: 6px;
  font-size: 0.938rem;
  font-weight: 600;
  cursor: pointer;
}

.place-order:hover:not(:disabled) {
  background: #1d4ed8;
}

.place-order:disabled {
  background: var(--color-surface-disabled);
  cursor: not-allowed;
}

.success-message {
  background: var(--color-success-soft);
  border: 1px solid var(--color-border-success);
  color: var(--color-on-success-soft);
  padding: 1rem;
  border-radius: 8px;
  margin-top: 1rem;
  font-size: 0.938rem;
}

.success-message a {
  margin-left: 0.5rem;
  color: var(--color-on-success-soft);
  font-weight: 600;
}
</style>
