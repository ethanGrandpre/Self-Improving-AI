'use strict';
importScripts('algorithms.js');
onmessage = ({data}) => {
  try {
    const names = ['baseline', 'candidate'];
    const result = Object.fromEntries(names.map(name => [name, {samples: [], outputs: []}]));
    if (names.some(name => !algorithms[data[name]])) throw new Error('Unknown implementation');
    // Warm up separately. Every timed result is also checked by the parent.
    for (const name of names) for (const values of data.cases) algorithms[data[name]](values);
    for (let repeat = 0; repeat < 5; repeat++) {
      for (const name of repeat % 2 ? names.slice().reverse() : names) {
        const started = performance.now();
        const results = data.cases.map(values => algorithms[data[name]](values));
        result[name].samples.push(performance.now() - started);
        result[name].outputs.push(results);
      }
    }
    postMessage(result);
  } catch (error) { postMessage({error: error.message}); }
};
