const $ = (s) => document.querySelector(s);

const el = (tag, text) => {
  const n = document.createElement(tag);
  if (text != null) n.textContent = text;
  return n;
};

const format = (n) => Number(n).toLocaleString("zh-CN");
export { $, el, format };
