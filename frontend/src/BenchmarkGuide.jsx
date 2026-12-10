import React, { useId } from 'react';
import BenchmarkModeIcon from './BenchmarkModeIcon';

export default function BenchmarkGuide({ modes, children }) {
  const headingId = useId();

  return (
    <section className="benchmark-guide" aria-labelledby={headingId}>
      <h3 id={headingId}>Evaluation modes</h3>
      <ul className="benchmark-modes" role="list">
        {modes.map(({ value, label, icon, description }) => (
          <li key={value}>
            <BenchmarkModeIcon kind={icon} />
            <div>
              <strong>{label}</strong>
              <p>{description}</p>
            </div>
          </li>
        ))}
      </ul>
      <details className="benchmark-example">
        <summary>Example question</summary>
        <div className="benchmark-example-content">{children}</div>
      </details>
    </section>
  );
}
