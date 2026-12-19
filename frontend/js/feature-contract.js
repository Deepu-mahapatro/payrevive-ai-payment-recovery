export const V1_FEATURES = [
    'payment_method',
    'error_source',
    'error_step',
    'error_reason',
    'amount_bucket',
    'hour_of_day',
    'day_of_week',
    'is_month_end',
    'bank_success_rate_1h',
    'bank_failure_count_1h',
    'method_success_rate_1h',
    'customer_success_rate_30d',
    'customer_failure_count_7d',
    'is_maintenance_window'
]

export const V2_FEATURES = [
    'payment_method',
    'error_source',
    'error_step',
    'error_reason',
    'amount_rupees',
    'hour_of_day',
    'day_of_week',
    'is_month_end',
    'bank_success_rate_1h',
    'bank_failure_count_1h',
    'method_success_rate_1h',
    'customer_success_rate_30d',
    'customer_failure_count_7d',
    'bank_history_count_1h',
    'method_history_count_1h',
    'customer_history_count_30d',
    'customer_history_count_7d',
    'bank_history_available',
    'method_history_available',
    'customer_history_available_30d',
    'customer_history_available_7d'
]

export function isV2(record) {
    return String(
        record.model_version ||
        record.compatibility?.feature_version ||
        ''
    ).startsWith('2.')
}

export function featureKeys(record) {
    return isV2(record)
        ? V2_FEATURES
        : V1_FEATURES
}

export function missingFeatures(record) {
    const features = record.features || {}

    return featureKeys(record).filter(
        key =>
            features[key] == null ||
            features[key] === '__missing__' ||
            record.compatibility?.missing_features?.includes(key)
    )
}

export function featureGroups(record) {
    const keys = featureKeys(record)
    const missing = missingFeatures(record)

    const coverage = group =>
        `${group.filter(k => !missing.includes(k)).length} / ${group.length}`

    const groups = {
        'Payment details': coverage(keys.slice(0, 4)),
        'Amount & calendar': coverage(keys.slice(4, 8)),
        'Historical measurements': coverage(keys.slice(8, 13))
    }

    if (isV2(record)) {
        groups['History counts'] = coverage(keys.slice(13, 17))
        groups['History availability flags'] = coverage(keys.slice(17, 21))
    } else {
        groups['Maintenance'] = coverage(keys.slice(13, 14))
    }

    return groups
}
