/*
File Name:   Navigation.tsx
Feature:  Navigation component for the site

Created On:   Around 25 OCT 2026
Created By:  Thane Thompson
AI Use Citation:
Assistance Tool:  Github Copilot using GPT-6 Astra
Scope of Help:  Generate boilerplate for the navigation component.

Last Modified On:  11/10/2026
Last Modified By:  Thane Thompson
AI Use:
  Assistance Tool:  Github Copilot using GPT-6 Astra
  Scope of Help:  Add navigation link for 50-50QuestionTest.tsx page
*/


import React from 'react';
import { Link } from 'react-router-dom';
import { Navbar, Nav, Container } from 'react-bootstrap';
import content from '../content.json';

function Navigation() {
  return (
    <Navbar aria-label="Main navigation" bg="dark" variant="dark" expand="lg" sticky="top" className="site-banner">
      <Container>
        <Navbar.Brand as={Link} to="/">{content.site.name}</Navbar.Brand>
        <Navbar.Toggle aria-controls="basic-navbar-nav" />
        <Navbar.Collapse id="basic-navbar-nav">
          <Nav className="ms-auto align-items-lg-center">
            <Nav.Link as={Link} to="/enhanced-debate/configuration">{content.nav.home}</Nav.Link>
            {/* <Nav.Link as={Link} to="/debate-room">{content.nav.debateRoom}</Nav.Link> */}
            {/* <Nav.Link as={Link} to="/enhanced-debate/configuration">{content.nav.enhancedDebate}</Nav.Link> */}
            <Nav.Link as={Link} to="/mmlu-evaluation">MMLU Test</Nav.Link>
            <Nav.Link as={Link} to="/50-50">{content.nav['50-50']}</Nav.Link>
            <Nav.Link as={Link} to="/forecasting-evaluation">Forecasting</Nav.Link>
            <Nav.Link as={Link} to="/collaboration-room">Collaboration Room</Nav.Link>
            <Nav.Link as={Link} to="/debate-archive">{content.nav.debateArchive}</Nav.Link>
            <Nav.Link as={Link} to="/findings">{content.nav.findings}</Nav.Link>
            {/* <Nav.Link as={Link} to="/faq">{content.nav.faq}</Nav.Link> */}
            {/* <Nav.Link as={Link} to="/contact">{content.nav.contact}</Nav.Link>
            <Nav.Link as={Link} to="/about">{content.nav.about}</Nav.Link> */}
          </Nav>
        </Navbar.Collapse>
      </Container>
    </Navbar>
  );
}

export default Navigation;
