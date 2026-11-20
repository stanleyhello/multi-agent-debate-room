/*
File Name:   Footer.tsx
Feature:  Footer component for the application

Created On:   10/29/2026
Created By:  Thane Thompson
AI Use Citation:
Assistance Tool:  Github Copilot using GPT-6 Astra
Scope of Help:  Generate boilerplate for the footer component.

Modified Date:  11/12/2026
Modified By:  Thane Thompson
Modifications:  Removed used links
*/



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
            <h5>Multi-Agent Debate Room</h5>
            <p>Testing Arguing AI systems.</p>
          </Col>
          <Col md={4}>
            <h5>Rooms</h5>
            <ul className="list-unstyled">
              <li><Link to="/" className="text-light">{content.nav.home}</Link></li>
              <li><Link to="/collaboration-room" className="text-light">Collaboration</Link></li>
              {/* <li><Link to="/debate-room" className="text-light">{content.nav.debateRoom}</Link></li> */}
              {/* <li><Link to="/about" className="text-light">{content.nav.about}</Link></li> */}
              {/* <li><Link to="/enhanced-debate/configuration" className="text-light">{content.nav.enhancedDebate}</Link></li> */}
              {/* <li><Link to="/contact" className="text-light">{content.nav.contact}</Link></li> */}
            </ul>
          </Col>
          <Col md={4}>
            <h5></h5>
            <p> </p>
          </Col>
        </Row>
        <Row className="mt-3">
          <Col className="text-center">
            <p className="mb-0">&copy; 2026 Multi-Agent Debate Room. All rights reserved.</p>
          </Col>
        </Row>
      </Container>
    </footer>
  );
}

export default Footer;
