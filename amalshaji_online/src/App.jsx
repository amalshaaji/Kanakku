import React, { useEffect, useRef, useState } from 'react';
import { mountPortfolioEffects } from './portfolioEffects.js';

const klarkiRepo = 'https://github.com/amalshaaji/KlarKI-EU-AI-Act-compliance-auditor';
const aerialVisionRepo = 'https://github.com/amalshaaji/smart-aerial-vision';
const kanakkuRepo = 'https://github.com/amalshaaji/Kanakku';

function Work() {
  return (
    <section id="work">
      <div className="wrap">
        <div className="sec-head editorial-heading" data-reveal>
          <h2>work</h2>
          <p>Selected AI and full-stack engineering projects in natural language processing, computer vision, and business software.</p>
        </div>
        <div className="projects">
          <article className="proj project-lavender project-featured" data-reveal>
            <div className="thumb"><svg viewBox="0 0 300 200" role="img" aria-label="A policy document checked against articles, with a compliance score ring"><rect width="300" height="200" fill="var(--illustration-surface)"/><rect x="40" y="28" width="120" height="144" fill="#fff" stroke="var(--illustration-ink)" strokeWidth="1.5"/><g fill="none" stroke="var(--illustration-ink)" strokeWidth="1.5"><rect x="54" y="46" width="12" height="12"/><rect x="54" y="72" width="12" height="12"/><rect x="54" y="98" width="12" height="12"/><rect x="54" y="124" width="12" height="12"/></g><g className="project-checks" fill="none" stroke="var(--illustration-ink)" strokeWidth="2"><path d="M56 52l3 3 6-7" pathLength="1"/><path d="M56 78l3 3 6-7" pathLength="1"/><path d="M56 130l3 3 6-7" pathLength="1"/></g><path d="M57 101l6 6M63 101l-6 6" stroke="var(--illustration-ink)" strokeWidth="2"/><path d="M76 52h70M76 78h56M76 104h66M76 130h48M54 152h80" stroke="var(--illustration-detail)" strokeWidth="3"/><circle cx="222" cy="100" r="40" fill="none" stroke="#fff" strokeWidth="8"/><path d="M222 60a40 40 0 1 1-38 52" fill="none" stroke="var(--illustration-ink)" strokeWidth="8"/><path d="M208 100l10 10 18-22" fill="none" stroke="var(--illustration-ink)" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round"/></svg></div>
            <div className="project-copy">
              <span className="eyebrow">AI compliance · NLP · RAG</span>
              <h3>KlarKI, EU AI Act &amp; GDPR Compliance Auditor</h3>
              <p className="proj-summary">Audits AI policy documents against EU AI Act and GDPR requirements within the user’s network.</p>
              <p>Built an Annex III risk classification and document audit pipeline using fine-tuned German BERT, spaCy named entity recognition (NER), ChromaDB retrieval, and a local large language model (LLM). The PDF report includes per-article scores, gaps, and recommendations.</p>
              <ul className="chips"><li>Python</li><li>FastAPI</li><li>BERT</li><li>spaCy</li><li>ChromaDB</li><li>Ollama</li><li>Triton / ONNX</li><li>React</li><li>TypeScript</li><li>Docker</li></ul>
              <a className="repo" href={klarkiRepo} aria-label="View KlarKI on GitHub">View on GitHub <span aria-hidden="true">↗</span></a>
            </div>
          </article>
          <article className="proj project-clay" data-reveal style={{ '--i': '0' }}>
            <div className="thumb"><svg viewBox="0 0 300 200" role="img" aria-label="A speech bubble scored against emotion labels"><rect width="300" height="200" fill="var(--illustration-surface)"/><path d="M36 48h104v64H84l-20 20v-20H36z" fill="#fff" stroke="var(--illustration-ink)" strokeWidth="1.5" strokeLinejoin="round"/><path d="M50 68h76M50 84h56" stroke="var(--illustration-detail)" strokeWidth="3"/><g stroke="var(--illustration-ink)" strokeWidth="1.5" fill="#fff"><rect x="172" y="46" width="92" height="12"/><rect x="172" y="72" width="92" height="12"/><rect x="172" y="98" width="92" height="12"/><rect x="172" y="124" width="92" height="12"/><rect x="172" y="150" width="92" height="12"/></g><g fill="var(--illustration-ink)"><rect x="172" y="46" width="78" height="12"/><rect x="172" y="72" width="22" height="12"/><rect x="172" y="98" width="54" height="12"/><rect x="172" y="124" width="12" height="12"/><rect x="172" y="150" width="34" height="12"/></g></svg></div>
            <div className="project-copy">
              <span className="eyebrow">NLP · machine learning</span>
              <h3>EmoTract, NLP Framework</h3>
              <p className="proj-summary">Classifies text across 28 emotion categories in real time.</p>
              <p>Implemented multi-label text classification with BERT and RoBERTa. Integrated model inference into a full-stack Django and React application and containerized it with Docker.</p>
              <ul className="chips"><li>Django</li><li>React</li><li>TypeScript</li><li>BERT</li><li>Docker</li></ul>
            </div>
          </article>
          <article className="proj project-sage" data-reveal style={{ '--i': '1' }}>
            <div className="thumb"><svg viewBox="0 0 300 200" role="img" aria-label="Top-down road with vehicles outlined by detection boxes"><rect width="300" height="200" fill="var(--illustration-surface)"/><path d="M0 70h300M0 130h300" stroke="var(--illustration-ink)" strokeWidth="1.5"/><path d="M10 100h30M70 100h30M130 100h30M190 100h30M250 100h30" stroke="var(--illustration-detail)" strokeWidth="3"/><g fill="var(--illustration-ink)"><rect x="52" y="78" width="34" height="16"/><rect x="204" y="106" width="46" height="18"/></g><rect x="128" y="77" width="28" height="15" fill="#fff" stroke="var(--illustration-ink)" strokeWidth="1.5"/><g className="project-detections" fill="none" stroke="var(--illustration-ink)" strokeWidth="1.5" strokeDasharray="5 4"><rect x="44" y="70" width="50" height="32"/><rect x="120" y="69" width="44" height="31"/><rect x="196" y="98" width="62" height="34"/></g><circle cx="98" cy="160" r="5" fill="var(--illustration-ink)"/><circle cx="98" cy="160" r="11" fill="none" stroke="var(--illustration-ink)" strokeWidth="1.5" strokeDasharray="4 3"/><path d="M150 20v22M139 31h22" stroke="var(--illustration-ink)" strokeWidth="1.5"/><circle cx="150" cy="31" r="7" fill="none" stroke="var(--illustration-ink)" strokeWidth="1.5"/></svg></div>
            <div className="project-copy">
              <span className="eyebrow">Computer vision</span>
              <h3>Smart Aerial Vision</h3>
              <p className="proj-summary">Detects road objects in aerial imagery and tracks them across video frames.</p>
              <p>Built an object detection and multi-object tracking pipeline for the 10 VisDrone2019 classes. Developed a Streamlit dashboard to review traffic analytics.</p>
              <ul className="chips"><li>Python</li><li>PyTorch</li><li>Ultralytics</li><li>OpenCV</li><li>SAHI</li><li>Streamlit</li><li>ONNX</li></ul>
              <a className="repo" href={aerialVisionRepo} aria-label="View Smart Aerial Vision on GitHub">View on GitHub <span aria-hidden="true">↗</span></a>
            </div>
          </article>
          <article className="proj project-sand" data-reveal style={{ '--i': '2' }}>
            <div className="thumb"><svg viewBox="0 0 300 200" role="img" aria-label="An invoice beside a business dashboard with payment totals"><rect width="300" height="200" fill="var(--illustration-surface)"/><rect x="32" y="28" width="116" height="146" rx="4" fill="#fff" stroke="var(--illustration-ink)" strokeWidth="1.5"/><path d="M48 48h54M48 62h34M48 84h84M48 108h84M48 132h84" stroke="var(--illustration-detail)" strokeWidth="3"/><path d="M48 96h44M112 96h20M48 120h34M112 120h20M48 154h34M104 154h28" stroke="var(--illustration-ink)" strokeWidth="2"/><rect x="170" y="40" width="98" height="112" rx="4" fill="#fff" stroke="var(--illustration-ink)" strokeWidth="1.5"/><path d="M182 56h48M182 68h30" stroke="var(--illustration-detail)" strokeWidth="3"/><path d="M182 132h74" stroke="var(--illustration-ink)" strokeWidth="1.5"/><g fill="var(--illustration-ink)"><rect x="186" y="110" width="14" height="22"/><rect x="210" y="98" width="14" height="34"/><rect x="234" y="84" width="14" height="48"/></g><circle cx="244" cy="158" r="22" fill="var(--illustration-surface)" stroke="var(--illustration-ink)" strokeWidth="1.5"/><g className="project-checks" fill="none" stroke="var(--illustration-ink)" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round"><path d="M234 158l7 7 13-15" pathLength="1"/></g></svg></div>
            <div className="project-copy">
              <span className="eyebrow">Full-stack · business finance</span>
              <h3>KanakkuPro</h3>
              <p className="proj-summary">Manages invoicing, payments, and financial reporting for business workspaces.</p>
              <p>Built a multi-tenant ERP with Django and PostgreSQL, including role-based teams, customer and catalog management, GST invoices, PDF downloads, and payment tracking. Added interactive workflows with HTMX and deployed the application on AWS.</p>
              <ul className="chips"><li>Python</li><li>Django</li><li>PostgreSQL</li><li>HTMX</li><li>Tailwind CSS</li><li>AWS</li></ul>
              <a className="repo" href={kanakkuRepo} aria-label="View KanakkuPro on GitHub">View on GitHub <span aria-hidden="true">↗</span></a>
            </div>
          </article>
        </div>
      </div>
    </section>
  );
}

function CaseStudies() {
  return (
    <section id="case-studies">
      <div className="wrap">
        <div className="sec-head editorial-heading" data-reveal>
          <h2>Case studies</h2>
          <p>Technical case studies in retrieval-augmented generation and computer vision, covering the problem, implementation, and output.</p>
        </div>
        <div className="case-studies">
          <article className="case-study" data-reveal>
            <div className="case-study-heading">
              <p className="eyebrow">AI compliance · NLP · RAG</p>
              <h3>KlarKI</h3>
            </div>
            <dl>
              <div>
                <dt>Problem</dt>
                <dd>Review AI policy documents against EU AI Act and GDPR requirements while keeping the documents on the user’s own network.</dd>
              </div>
              <div>
                <dt>Approach</dt>
                <dd>Classify the system’s Annex III risk tier. Process policy text with fine-tuned German BERT and spaCy, retrieve relevant requirements from ChromaDB, and use a local LLM for retrieval-augmented review.</dd>
              </div>
              <div>
                <dt>Output</dt>
                <dd>Generate a PDF with per-article compliance scores, identified gaps, and recommendations for review.</dd>
              </div>
            </dl>
            <a className="repo" href={klarkiRepo} aria-label="View the KlarKI source code on GitHub">View source <span aria-hidden="true">↗</span></a>
          </article>
          <article className="case-study" data-reveal style={{ '--i': 1 }}>
            <div className="case-study-heading">
              <p className="eyebrow">Computer vision · Object tracking</p>
              <h3>Smart Aerial Vision</h3>
            </div>
            <dl>
              <div>
                <dt>Problem</dt>
                <dd>Identify road objects in aerial imagery and follow their movement through video to support traffic analysis.</dd>
              </div>
              <div>
                <dt>Approach</dt>
                <dd>Use object detection to identify the 10 VisDrone2019 classes and multi-object tracking to follow individual detections across video frames.</dd>
              </div>
              <div>
                <dt>Output</dt>
                <dd>Present detection and tracking results in a Streamlit dashboard for traffic analysis.</dd>
              </div>
            </dl>
            <a className="repo" href={aerialVisionRepo} aria-label="View the Smart Aerial Vision source code on GitHub">View source <span aria-hidden="true">↗</span></a>
          </article>
        </div>
      </div>
    </section>
  );
}

function About() {
  return (
    <section id="about" className="about-section">
      <div className="wrap about-layout">
        <div className="about-intro" data-reveal>
          <span className="eyebrow">About</span>
          <h2>I build AI applications from model to production.</h2>
          <div className="about-bio">
            <p>I’m Amal Shaji, an AI engineer specializing in natural language processing (NLP), retrieval-augmented generation (RAG), and computer vision. I build end-to-end machine learning applications, from transformer fine-tuning and model inference to REST APIs and accessible React interfaces.</p>
            <p>I collaborate with founders, product teams, and designers to develop minimum viable products (MVPs) and redesign existing applications.</p>
          </div>
        </div>

        <figure className="about-media" data-reveal style={{ '--i': 1 }}>
          <img
            src="/images/charles-adrien-fournier-code.jpg"
            alt="Laptop displaying source code in a purple-lit workspace"
            width="1377"
            height="1800"
            loading="lazy"
          />
        </figure>

        <div className="about-detail" data-reveal style={{ '--i': 2 }}>
          <div className="about-expertise">
            <h3>Areas of expertise</h3>
            <ul className="focus" role="list">
              <li>Natural language processing (NLP) and transformer fine-tuning</li>
              <li>Retrieval-augmented generation (RAG) and vector search</li>
              <li>Model inference and serving with ONNX, NVIDIA Triton, and Docker</li>
              <li>Machine learning application development with Python, FastAPI, and React</li>
            </ul>
          </div>
          <ProfileStats />
        </div>
      </div>
    </section>
  );
}

function Experience() {
  return (
    <section id="experience">
      <div className="wrap credential-layout">
        <div className="credential-heading" data-reveal><h2>Experience</h2></div>
        <ol className="experience-list">
          <li className="experience-entry" data-reveal>
            <div className="credential-meta">
              <span className="credential-date"><time dateTime="2025-12">Dec 2025</time> to <time dateTime="2026-09">Sep 2026</time></span>
              <p>Full-time · On-site</p>
            </div>
            <h3>Associate Software Engineer</h3>
            <p className="credential-organization">Mousepoint Innovations</p>
            <ul className="chips"><li>Python</li><li>SQL</li></ul>
          </li>
          <li className="experience-entry" data-reveal style={{ '--i': '1' }}>
            <div className="credential-meta">
              <span className="credential-date"><time dateTime="2024-02">Feb 2024</time> to <time dateTime="2025-03">Mar 2025</time></span>
              <p>Full-time · Hybrid</p>
            </div>
            <h3>Internship Trainee</h3>
            <p className="credential-organization">Luminar Technolab</p>
            <ul className="chips"><li>IT Infrastructure</li><li>Infrastructure Tech</li></ul>
          </li>
        </ol>
      </div>
    </section>
  );
}

function Education() {
  return (
    <section id="education">
      <div className="wrap credential-layout">
        <div className="credential-heading" data-reveal><h2>Education</h2></div>
        <article className="education-entry" data-reveal>
          <time className="credential-date" dateTime="2026-02">Feb 2026</time>
          <h3>Amrita Vishwa Vidyapeetham</h3>
          <p className="credential-organization">Bachelor of Computer Application, AI &amp; Data Science</p>
          <p className="education-description">Pursuing a Bachelor of Computer Application in AI &amp; Data Science, with coursework in machine learning, data analytics, and MERN stack development. Practical work includes full-stack applications, REST API development, and secure authentication.</p>
          <ul className="chips"><li>AI</li><li>Data Science</li><li>MERN</li><li>Machine Learning</li></ul>
        </article>
      </div>
    </section>
  );
}

const skillGroups = [
  {
    title: "AI and machine learning",
    items: [
      "Natural Language Processing (NLP)",
      "Computer Vision",
      "BERT / RoBERTa",
      "Model Fine-Tuning",
      "Named Entity Recognition (NER)",
      "Object Detection & Tracking",
      "Regression & Classification",
    ],
  },
  {
    title: "LLMs and retrieval",
    items: [
      "Retrieval-Augmented Generation (RAG)",
      "Local Large Language Models (Ollama)",
      "ChromaDB",
      "Text Embeddings",
      "Prompt Engineering",
    ],
  },
  {
    title: "ML frameworks",
    items: [
      "PyTorch",
      "scikit-learn",
      "spaCy",
      "Ultralytics",
      "OpenCV",
      "SAHI",
      "Pandas",
    ],
  },
  {
    title: "Backend Development and APIs",
    items: [
      "Python",
      "FastAPI",
      "Django",
      "Node.js",
      "Express.js",
      "RESTful APIs",
      "SQL",
      "MongoDB",
    ],
  },
  {
    title: "Frontend Development",
    items: [
      "React",
      "TypeScript",
      "JavaScript ES6+",
      "HTML5 & CSS3",
      "Tailwind CSS",
      "Streamlit",
      "Recharts",
    ],
  },
  {
    title: "MLOps and Model Deployment",
    items: [
      "Docker",
      "ONNX",
      "NVIDIA Triton",
      "Git & Version Control",
      "Performance Tuning",
    ],
  },
];

function Skills() {
  return (
    <section id="skills">
      <div className="wrap">
        <div className="sec-head editorial-heading" data-reveal><h2>skills</h2><p>Technical skills in machine learning, model deployment, backend APIs, and frontend development.</p></div>
        <div className="skills">
          {skillGroups.map(({ title, items }, index) => (
            <article className="skill-card" key={title} data-reveal style={{ '--i': index % 3 }}>
              <h3>{title}</h3>
              <ul className="skill-items" role="list">
                {items.map((item) => <li key={item}>{item}</li>)}
              </ul>
            </article>
          ))}
        </div>
        <CurrentWork />
      </div>
    </section>
  );
}

function Contact() {
  const email = 'amalshaji.connect@gmail.com';
  const [copyStatus, setCopyStatus] = useState('idle');
  const resetTimer = useRef();

  useEffect(() => () => window.clearTimeout(resetTimer.current), []);

  async function copyEmail() {
    try {
      await navigator.clipboard.writeText(email);
      setCopyStatus('copied');
    } catch {
      setCopyStatus('error');
    }
    window.clearTimeout(resetTimer.current);
    resetTimer.current = window.setTimeout(() => setCopyStatus('idle'), 1800);
  }

  return (
    <section id="contact">
      <div className="wrap">
        <div className="card contact" data-reveal>
          <span className="eyebrow">Contact</span>
          <h2>Let’s talk.</h2>
          <p>I’m available for full-time AI Engineer and Machine Learning Engineer roles and welcome inquiries about AI application development.</p>
          <div className="mail">
            <a className="mail-address" href={`mailto:${email}`}>{email}</a>
            <div className="contact-actions">
              <button className="btn primary copy-email" type="button" onClick={copyEmail}>
                <span className="copy-email-label" aria-hidden={copyStatus === 'copied'}>Copy email</span>
                {copyStatus === 'copied' && <span className="copy-email-success"><span aria-hidden="true">✓</span> Copied</span>}
              </button>
              <a className="btn contact-linkedin" href="https://www.linkedin.com/in/amalshaji1/">LinkedIn <span aria-hidden="true">↗</span></a>
              <a className="btn contact-whatsapp" href="https://wa.me/917594023452">WhatsApp <span aria-hidden="true">↗</span></a>
            </div>
            <span className={copyStatus === 'error' ? 'copy-email-status' : 'visually-hidden'} role="status">
              {copyStatus === 'error' && 'Select the address to copy.'}
              {copyStatus === 'copied' && 'Email address copied.'}
            </span>
          </div>
        </div>
      </div>
    </section>
  );
}

function Header() {
  return (
    <header className="island" id="island">
      <div className="isl">
        <a className="brand" href="#top">Amal Shaji</a>
        <nav aria-label="Sections" id="isl-nav">
          <span className="slider" aria-hidden="true" />
          <a href="#about">About</a>
          <a href="#work">Work</a>
          <a href="#case-studies">Case studies</a>
          <a href="#skills">Skills</a>
          <a href="#experience">Experience</a>
          <a href="#education">Education</a>
        </nav>
        <div className="header-actions">
          <a className="btn header-contact" href="#contact">Let’s talk <span aria-hidden="true">↗</span></a>
          <button className="isl-toggle" id="isl-toggle" type="button" aria-expanded="false" aria-controls="isl-nav" aria-label="Open menu"><i /><i /></button>
        </div>
      </div>
    </header>
  );
}

function Hero() {
  return (
    <div className="hero">
      <div className="wrap hero-content">
        <h1 className="hero-title">
          <span className="hero-name-line">
            <span className="hero-intro" data-hero-reveal>Hi, I am</span>{' '}
            <span className="hero-mask"><span className="hero-name" data-hero-reveal>Amal Shaji</span></span>
          </span>{' '}
          <span className="hero-role-line hero-mask">
            <span className="hero-role" data-hero-reveal>AI Engineer</span>
          </span>
        </h1>
        <p className="hero-availability" data-hero-reveal>Available for full-time AI engineering roles</p>
      </div>
    </div>
  );
}

function ProfileStats() {
  return (
    <dl className="profile-stats">
      <div className="stat"><dt>Years of experience</dt><dd>2+</dd></div>
      <div className="stat"><dt>Featured projects</dt><dd>4</dd></div>
      <div className="stat"><dt>Technologies</dt><dd>12+</dd></div>
    </dl>
  );
}

function CurrentWork() {
  return (
    <div className="card now current-work">
      <span className="eyebrow">Currently building</span>
      <h3><span id="typed">NLP models</span><span className="caret" aria-hidden="true" /></h3>
      <p>AI · Machine Learning · Full-Stack</p>
    </div>
  );
}

function Footer() {
  return (
    <footer>
      <div className="wrap" data-reveal>
        <span>© 2026 Amal Shaji</span>
        <a href="#top">Back to top <span aria-hidden="true">↑</span></a>
      </div>
    </footer>
  );
}

export default function App() {
  const portfolio = useRef(null);

  useEffect(() => mountPortfolioEffects(portfolio.current), []);

  return (
    <div ref={portfolio} id="top" className="portfolio-shell">
      <div className="progress" id="progress" aria-hidden="true" />

      <Header />

      <main>
        <Hero />

        <About />

        <Work />

        <CaseStudies />

        <Skills />

        <Experience />

        <Education />

        <Contact />
      </main>

      <Footer />
    </div>
  );
}
