let count = 0;
onMessage((message) => {
  count += 1;
  postMessage({ message, count });
});
