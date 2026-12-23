# INHERIT Documentation Index

This directory contains the governing specification, architecture documentation, Architecture Decision Records (ADRs), deployment runbooks, testing documentation, and engineering reports for **INHERIT**.

Return to the [root README](../README.md).

## Product & Specification

- [Master Product, Architecture & Engineering Specification (`INHERIT.docx`)](product/INHERIT.docx)
- [Demo Environment & Walkthrough](DEMO_ENVIRONMENT.md)
- [Development Roadmap](DEVELOPMENT_ROADMAP.md)
- [Development Progress](DEVELOPMENT_PROGRESS.md)
- [Known Issues](KNOWN_ISSUES.md)
- [Private Beta Plan](PRIVATE_BETA_PLAN.md)

## Architecture & Decisions

- [System Architecture](architecture/SYSTEM_ARCHITECTURE.md)
- [Database Design](architecture/DATABASE_DESIGN.md)
- [Tenancy Model](architecture/TENANCY_MODEL.md)
- [Security Model](architecture/SECURITY_MODEL.md)
- [API Conventions](architecture/API_CONVENTIONS.md)
- [Observability](architecture/OBSERVABILITY.md)
- [ADR-001: Modular Monolith & PostgreSQL RLS](adr/ADR-001-modular-monolith-and-postgresql-rls.md)
- [ADR-002: Keyword Search Before Embeddings](adr/ADR-002-keyword-search-before-embeddings.md)
- [ADR-003: Managed Auth Adapter Boundary](adr/ADR-003-managed-auth-adapter-boundary.md)
- [ADR-004: BharatCode Dev-Only & Provider Abstraction](adr/ADR-004-bharatcode-dev-only-and-provider-abstraction.md)
- [ADR-005: Immutable Handover Versions & Dispositions](adr/ADR-005-immutable-handover-versions-and-dispositions.md)

## Local Setup, Security & Deployment

- [Local Development Guide](LOCAL_DEVELOPMENT.md)
- [Backup & Recovery](BACKUP_AND_RECOVERY.md)
- [Staging Threat Model](security/STAGING_THREAT_MODEL.md)
- [Environment Configuration](deployment/ENVIRONMENT_CONFIGURATION.md)
- [Container Deployment](deployment/CONTAINER_DEPLOYMENT.md)
- [OIDC Integration Guide](deployment/OIDC_INTEGRATION_GUIDE.md)
- [GitHub Integration Setup](deployment/GITHUB_INTEGRATION_SETUP.md)
- [Managed PostgreSQL Setup](deployment/MANAGED_POSTGRESQL_SETUP.md)
- [S3 Object Storage Setup](deployment/S3_OBJECT_STORAGE_SETUP.md)
- [Malware Scanning Setup](deployment/MALWARE_SCANNING_SETUP.md)

## AI, Evaluation & Testing

- [AI Evaluation](ai/AI_EVALUATION.md)
- [AI Provider Readiness](ai/AI_PROVIDER_READINESS.md)
- [Knowledge Engine Evaluation](ai/KNOWLEDGE_ENGINE_EVALUATION.md)
- [GitHub Intelligence Evaluation](ai/GITHUB_INTELLIGENCE_EVALUATION.md)
- [Handover & Onboarding Evaluation](ai/HANDOVER_ONBOARDING_EVALUATION.md)
- [Testing Strategy](testing/TESTING_STRATEGY.md)
- [End-to-End Test Strategy](testing/END_TO_END_TEST_STRATEGY.md)
- [PostgreSQL RLS Verification](testing/POSTGRESQL_RLS_VERIFICATION.md)
- [Performance Baseline](testing/PERFORMANCE_BASELINE.md)

## Key Recent Engineering Reports

- [Part 19 Complete Implementation Report](reports/PART_19_COMPLETE_IMPLEMENTATION_REPORT.md)
- [Part 20 Final Completion & Closure Report](reports/PART_20_FINAL_COMPLETION_AND_CLOSURE_REPORT.md)
- [Part 20.7.6 Final GitHub Recovery Acceptance](reports/PART_20_7_6_FINAL_GITHUB_RECOVERY_ACCEPTANCE.md)
- [Part 21.1 Complete UI/UX Transformation](reports/PART_21_1_COMPLETE_UI_UX_TRANSFORMATION.md)
- [Part 21.2 Full Product Page Redesign](reports/PART_21_2_FULL_PRODUCT_PAGE_REDESIGN.md)
