import React from 'react';
import { Link } from 'react-router-dom';
import content from '../content.json';

function FAQ() {
  const { faq: pageContent } = content;

  return (
    <div className="app-page">
      <header>
        <h1>{pageContent.headerTitle}</h1>
        <p>{pageContent.headerSubtitle}</p>
      </header>

      <p className="page-notice">{pageContent.costNotice}</p>

      {pageContent.categories.map((category, categoryIndex) => (
        <section className="page-section" aria-labelledby={`faq-category-${categoryIndex}`} key={categoryIndex}>
          <h2 id={`faq-category-${categoryIndex}`}>{category.category}</h2>
          {category.questions.map((faq, faqIndex) => (
            <details className="page-faq" name={`faq-${categoryIndex}`} key={faqIndex}>
              <summary>{faq.question}</summary>
              <p>{faq.answer}</p>
            </details>
          ))}
        </section>
      ))}

      <article className="page-callout">
        <h2>{pageContent.ctaTitle}</h2>
        <p>{pageContent.ctaSubtitle}</p>
        <Link className="page-button" to="/enhanced-debate/configuration">{pageContent.ctaButton}</Link>
      </article>
    </div>
  );
}

export default FAQ;
