/* Real executable implementations; shared with the worker and Node checks. */
const algorithms = {
  set: values => [...new Set(values)].sort((a, b) => a - b),
  linear: values => {
    const sorted = values.slice().sort((a, b) => a - b);
    return sorted.filter((value, index) => index === 0 || value !== sorted[index - 1]);
  },
  quadratic: values => values.filter((value, index, all) => all.indexOf(value) === index).sort((a, b) => a - b)
};
if (typeof module !== 'undefined') module.exports = algorithms;
