document.querySelectorAll('[data-section]').forEach((button) => {
  button.addEventListener('click', () => {
    const scope = button.closest('.prototype') || document;
    scope.querySelectorAll('[data-section]').forEach((item) => item.classList.remove('active'));
    button.classList.add('active');
    const toast = scope.querySelector('.demo-toast');
    if (toast) {
      toast.textContent = `${button.textContent.trim()} selected — demo only`;
      toast.classList.add('show');
      clearTimeout(window.adminConceptToast);
      window.adminConceptToast = setTimeout(() => toast.classList.remove('show'), 1600);
    }
  });
});

document.querySelectorAll('[data-demo]').forEach((button) => {
  button.addEventListener('click', () => {
    const toast = document.querySelector('.demo-toast');
    if (!toast) return;
    toast.textContent = button.dataset.demo;
    toast.classList.add('show');
    clearTimeout(window.adminConceptToast);
    window.adminConceptToast = setTimeout(() => toast.classList.remove('show'), 1800);
  });
});

document.querySelectorAll('[data-filter]').forEach((button) => {
  button.addEventListener('click', () => {
    button.parentElement.querySelectorAll('[data-filter]').forEach((item) => item.classList.remove('active'));
    button.classList.add('active');
  });
});

