// Подтверждение удаления и переключение полей операции.
document.querySelectorAll('form[data-confirm]').forEach(form => {
    form.addEventListener('submit', event => {
        if (!window.confirm(form.dataset.confirm)) event.preventDefault();
    });
});
const kind = document.getElementById('kind');
if (kind) {
    const category = document.getElementById('category');
    const recipient = document.getElementById('recipient');
    function updateFields() {
        const transfer = kind.value === 'transfer';
        document.getElementById('category-field').hidden = transfer;
        document.getElementById('recipient-field').hidden = !transfer;
        category.disabled = transfer;
        category.required = !transfer;
        recipient.disabled = !transfer;
        recipient.required = transfer;
        for (const option of category.options) {
            option.hidden = Boolean(option.dataset.kind && option.dataset.kind !== kind.value);
            option.disabled = option.hidden;
        }
        if (category.selectedOptions[0]?.disabled) category.value = '';
    }
    kind.addEventListener('change', updateFields);
    updateFields();
}
