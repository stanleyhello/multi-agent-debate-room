import React, { useState } from 'react';
import content from '../content.json';

function Contact() {
  const [formData, setFormData] = useState({ name: '', email: '', phone: '', subject: '', message: '' });
  const contactInfo = content.contact.info;
  const formText = content.contact.form;

  const handleChange = (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    setFormData({ ...formData, [e.target.name]: e.target.value });
  };

  const handleSubmit = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
  };

  return (
    <div className="app-page">
      <header>
        <h1>{content.contact.headerTitle}</h1>
        <p>{content.contact.headerSubtitle}</p>
      </header>

      <article>
        <h2>{contactInfo.title}</h2>
        <h3>{contactInfo.addressLabel}</h3>
        <p>
          {contactInfo.addressLines.map((line, index) => (
            <React.Fragment key={`${line}-${index}`}>
              {line}{index < contactInfo.addressLines.length - 1 ? <br /> : null}
            </React.Fragment>
          ))}
        </p>
        <h3>{contactInfo.phoneLabel}</h3>
        <p><a href="tel:+15551234567">{contactInfo.phone}</a></p>
        <h3>{contactInfo.emailLabel}</h3>
        <p><a href={`mailto:${contactInfo.email}`}>{contactInfo.email}</a></p>
        <h3>{contactInfo.hoursLabel}</h3>
        <p>
          {contactInfo.hoursLines.map((line, index) => (
            <React.Fragment key={`${line}-${index}`}>
              {line}{index < contactInfo.hoursLines.length - 1 ? <br /> : null}
            </React.Fragment>
          ))}
        </p>
      </article>

      <article>
        <h2>{formText.title}</h2>
        <p role="alert" className="page-notice" id="contact-unavailable">{formText.unavailable}</p>
        <form onSubmit={handleSubmit}>
          <fieldset disabled aria-describedby="contact-unavailable" className="page-fields">
            <label htmlFor="contact-name">{formText.nameLabel}
              <input className="page-input" id="contact-name" type="text" name="name" value={formData.name}
                onChange={handleChange} required placeholder={formText.namePlaceholder} />
            </label>
            <label htmlFor="contact-email">{formText.emailLabel}
              <input className="page-input" id="contact-email" type="email" name="email" value={formData.email}
                onChange={handleChange} required placeholder={formText.emailPlaceholder} />
            </label>
            <label htmlFor="contact-phone">{formText.phoneLabel}
              <input className="page-input" id="contact-phone" type="tel" name="phone" value={formData.phone}
                onChange={handleChange} placeholder={formText.phonePlaceholder} />
            </label>
            <label htmlFor="contact-subject">{formText.subjectLabel}
              <input className="page-input" id="contact-subject" type="text" name="subject" value={formData.subject}
                onChange={handleChange} required placeholder={formText.subjectPlaceholder} />
            </label>
            <label htmlFor="contact-message">{formText.messageLabel}
              <textarea id="contact-message" rows={5} name="message" value={formData.message}
                onChange={handleChange} required placeholder={formText.messagePlaceholder} />
            </label>
            <button type="submit" disabled>{formText.send}</button>
          </fieldset>
        </form>
      </article>
    </div>
  );
}

export default Contact;
