export function installVerifiedTestRecovery(api, page) {
    const supported = [
        'overview', 'recovery', 'outcomes', 'reports'
    ];

    if (!supported.includes(page)) return;

    if (document.getElementById('verified-test-recovery')) {
        return;
    }

    const panel = document.createElement('details');

    panel.id = 'verified-test-recovery';

    panel.style.cssText = `
        border:1px solid #64748b55;
        border-radius:12px;
        padding:20px;
        margin:16px 0;
    `;

    panel.innerHTML = `
        <summary>Test recovery totals and manual tools</summary>
        <p>Verified manual and automatic Test repayments.</p>
        <h2 id="verified-test-amount">Loading...</h2>
        <p id="verified-test-count"></p>
        <p>Test Mode only — no real revenue or live learning.</p>

        ${page === 'recovery' ? `
            <label>Original failed payment ID</label>
            <input
                id="test-recovery-payment"
                placeholder="pay_..."
                autocomplete="off"
            />
            <button id="authorize-test-recovery">
                Authorize manual Test recovery
            </button>
        ` : ''}

        <p id="verified-test-message"></p>
    `;

    const view = document.getElementById('view');

    if (!view) return;

    view.before(panel);

    const paymentInput = panel.querySelector(
        '#test-recovery-payment'
    );

    if (paymentInput) {
        paymentInput.value =
            new URLSearchParams(location.search)
                .get('id') || '';

        const syncSelectedPayment = () => {
            const selected = document.getElementById('case');

            if (selected && !paymentInput.value) {
                paymentInput.value = selected.value;
            }
        };

        syncSelectedPayment();

        setTimeout(syncSelectedPayment, 1500);
    }



    const message = panel.querySelector(
        '#verified-test-message'
    );

    const money = amount => (
        Number(amount) / 100
    ).toLocaleString('en-IN', {
        style: 'currency',
        currency: 'INR'
    });

    async function refresh() {
        try {
            const data = await api(
                'test-recovery/summary'
            );

            panel.querySelector(
                '#verified-test-amount'
            ).textContent = money(
                data.recovered_amount_paise
            );

            panel.querySelector(
                '#verified-test-count'
            ).textContent =
                `${data.verified_count} verified recoveries`;

        } catch (error) {
            panel.querySelector(
                '#verified-test-amount'
            ).textContent = 'Unavailable';

            message.textContent =
                'Recovery API error: ' + error.message;
        }
    }

    async function loadCheckout() {
        if (window.Razorpay) return;

        await new Promise((resolve, reject) => {
            const script = document.createElement('script');

            script.src =
                'https://checkout.razorpay.com/v1/checkout.js';

            script.onload = resolve;
            script.onerror = reject;

            document.head.appendChild(script);
        });
    }

    const button = panel.querySelector(
        '#authorize-test-recovery'
    );

    if (button) {
        button.addEventListener('click', async () => {
            const paymentId = panel.querySelector(
                '#test-recovery-payment'
            ).value.trim();

            if (!paymentId.startsWith('pay_')) {
                message.textContent =
                    'Enter a valid failed payment ID.';
                return;
            }

            if (!window.confirm(
                'Authorize repayment of this order in Test Mode?'
            )) return;

            button.disabled = true;

            try {
                const order = await api(
                    'test-recovery/authorize',
                    {
                        payment_id: paymentId,
                        confirm: true
                    },
                    'POST'
                );

                await loadCheckout();

                const checkout = new window.Razorpay({
                    key: order.key,
                    order_id: order.order_id,
                    amount: order.amount,
                    currency: order.currency,
                    name: 'PayRevive Test Recovery',
                    description: 'Authorized test repayment',

                    handler: async response => {
                        try {
                            message.textContent =
                                'Verifying captured repayment...';

                            const result = await api(
                                'test-recovery/verify',
                                {
                                    ...response,
                                    original_payment_id: paymentId
                                },
                                'POST'
                            );

                            message.textContent =
                                result.status === 'VERIFIED'
                                ? 'Test recovery verified successfully.'
                                : 'Recovery not yet verified.';

                            if (result.status === 'VERIFIED') {
                                const target = new URL(location.href);
                                target.searchParams.set('source', 'test');
                                target.searchParams.set('id', paymentId);
                                location.replace(target.href);
                                return;
                            }
                            await refresh();

                        } catch (error) {
                            message.textContent =
                                'Verification failed: ' +
                                error.message;
                        } finally {
                            button.disabled = false;
                        }
                    },

                    modal: {
                        ondismiss: () => {
                            button.disabled = false;
                        }
                    }
                });

                checkout.on('payment.failed', () => {
                    message.textContent =
                        'Test repayment failed. No revenue recorded.';
                });

                checkout.open();

            } catch (error) {
                message.textContent = error.message;
                button.disabled = false;
            }
        });
    }

    refresh();
}


