/*
File Name:   Navigation.tsx
Feature:  Navigation component for the site

Created On:   10/19/2026
Created By:  Thane Thompson
AI Use Citation:
Assistance Tool:  Github Copilot using GPT-6 Astra
Scope of Help:  Generate boilerplate for the navigation component.

Last Modified On:  11/10/2026
Last Modified By:  Thane Thompson
Modifications:  Adjust navigation links for agreed to page displays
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
            {/* Rooms  */}
            <div
              role="group"
              aria-labelledby="nav-rooms-label"
              className="position-relative d-flex flex-column flex-lg-row border border-secondary rounded px-1 pt-1 mt-2 mb-1 my-lg-0 me-lg-2"
            >
              <small id="nav-rooms-label" className="position-absolute top-0 start-0 translate-middle-y ms-2 px-1 bg-dark text-white-50">
                Rooms
              </small>
              <Nav.Link as={Link} to="/enhanced-debate/configuration">{content.nav.home}</Nav.Link>
              <Nav.Link as={Link} to="/collaboration-room">Collaboration</Nav.Link>
              <Nav.Link as={Link} to="/debate-archive">{content.nav.debateArchive}</Nav.Link>
            </div>
            {/* <Nav.Link as={Link} to="/debate-room">{content.nav.debateRoom}</Nav.Link> */}
            {/* <Nav.Link as={Link} to="/enhanced-debate/configuration">{content.nav.enhancedDebate}</Nav.Link> */}
            {/* Tests  */}
            <div
              role="group"
              aria-labelledby="nav-tests-label"
              className="position-relative d-flex flex-column flex-lg-row border border-secondary rounded px-1 pt-1 mt-2 mb-1 my-lg-0 me-lg-2"
            >
              <small id="nav-tests-label" className="position-absolute top-0 start-0 translate-middle-y ms-2 px-1 bg-dark text-white-50">
                Tests
              </small>
              <Nav.Link as={Link} to="/mmlu-evaluation">MMLU</Nav.Link>
              <Nav.Link as={Link} to="/50-50">{content.nav['50-50']}</Nav.Link>
              <Nav.Link as={Link} to="/forecasting-evaluation">Forecasting</Nav.Link>
            </div>

            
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
