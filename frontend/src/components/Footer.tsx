import React from 'react';
import { Container, Row, Col } from 'react-bootstrap';
import { Link } from 'react-router-dom';
import content from '../content.json';

function Footer() {
  return (
    <footer className="bg-dark text-light py-4 mt-5">
      <Container>
        <Row>
          <Col md={4}>
            <h5>Business Name</h5>
            <p>Your trusted partner for quality services.</p>
          </Col>
          <Col md={4}>
            <h5>Quick Links</h5>
            <ul className="list-unstyled">
              <li><Link to="/" className="text-light">{content.nav.home}</Link></li>
              <li><Link to="/debate-room" className="text-light">{content.nav.debateRoom}</Link></li>
              <li><Link to="/about" className="text-light">{content.nav.about}</Link></li>
              <li><Link to="/enhanced-debate/configuration" className="text-light">{content.nav.enhancedDebate}</Link></li>
              <li><Link to="/contact" className="text-light">{content.nav.contact}</Link></li>
            </ul>
          </Col>
          <Col md={4}>
            <h5>Contact Info</h5>
            <p>
              Email: info@business.com<br />
              Phone: (555) 123-4567<br />
              Address: 123 Business St, City, State 12345
            </p>
          </Col>
        </Row>
        <Row className="mt-3">
          <Col className="text-center">
            <p className="mb-0">&copy; 2024 Business Name. All rights reserved.</p>
          </Col>
        </Row>
      </Container>
    </footer>
  );
}

export default Footer;
