document.querySelectorAll('[data-demo]').forEach((button)=>button.addEventListener('click',()=>{
  const toast=document.querySelector('.toast');
  toast.textContent=button.dataset.demo;
  toast.classList.add('show');
  clearTimeout(window.demoToast);
  window.demoToast=setTimeout(()=>toast.classList.remove('show'),1800);
}));

