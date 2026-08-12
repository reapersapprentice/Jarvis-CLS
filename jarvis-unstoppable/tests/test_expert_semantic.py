"""Tests for embedding-based semantic expert domain detection and 14 domain profiles."""
from unittest.mock import MagicMock, patch


class TestDomainProfiles:
    """Test all 14 domain profiles are defined correctly."""

    def test_14_profiles_registered(self):
        from app.expert.profiles import ALL_PROFILES
        assert len(ALL_PROFILES) == 14

    def test_all_profiles_have_required_fields(self):
        from app.expert.profiles import ALL_PROFILES
        for p in ALL_PROFILES:
            assert p.name, "Profile missing name"
            assert p.display_name, f"{p.name} missing display_name"
            assert p.description, f"{p.name} missing description"
            assert len(p.keywords) >= 5, f"{p.name} has too few keywords ({len(p.keywords)})"
            assert p.planning_prompt, f"{p.name} missing planning_prompt"
            assert p.output_contract, f"{p.name} missing output_contract"

    def test_unique_profile_names(self):
        from app.expert.profiles import ALL_PROFILES
        names = [p.name for p in ALL_PROFILES]
        assert len(names) == len(set(names)), "Duplicate profile names found"

    def test_new_profiles_exist(self):
        from app.expert.profiles import (
            CAD_DESIGNER,
            INDUSTRIAL_DESIGNER,
            INVENTOR,
            PROTOTYPE_BUILDER,
            SYSTEMS_ENGINEERING,
            TECHNICAL_DESIGNER,
        )
        assert SYSTEMS_ENGINEERING.name == "systems_engineering"
        assert INVENTOR.name == "inventor"
        assert INDUSTRIAL_DESIGNER.name == "industrial_designer"
        assert PROTOTYPE_BUILDER.name == "prototype_builder"
        assert CAD_DESIGNER.name == "cad_designer"
        assert TECHNICAL_DESIGNER.name == "technical_designer"

    def test_original_profiles_unchanged(self):
        from app.expert.profiles import (
            CYBERSECURITY,
            DESIGN,
            DIAGNOSTICS,
            ELECTRICAL_ENGINEERING,
            MECHANICAL_ENGINEERING,
            OPERATIONS,
            ROBOTICS,
            SOFTWARE_ENGINEERING,
        )
        assert SOFTWARE_ENGINEERING.name == "software_engineering"
        assert MECHANICAL_ENGINEERING.name == "mechanical_engineering"
        assert ELECTRICAL_ENGINEERING.name == "electrical_engineering"
        assert CYBERSECURITY.name == "cybersecurity"
        assert ROBOTICS.name == "robotics"
        assert DESIGN.name == "design"
        assert DIAGNOSTICS.name == "diagnostics"
        assert OPERATIONS.name == "operations"


class TestKeywordDetection:
    """Test keyword-based domain detection (fallback)."""

    def test_software_keywords(self):
        from app.expert.router import detect_domains_keyword
        results = detect_domains_keyword("I need help debugging my Python API endpoint")
        names = [p.name for p in results]
        assert "software_engineering" in names

    def test_mechanical_keywords(self):
        from app.expert.router import detect_domains_keyword
        results = detect_domains_keyword("What material should I use for this CNC machined bracket?")
        names = [p.name for p in results]
        assert "mechanical_engineering" in names

    def test_electrical_keywords(self):
        from app.expert.router import detect_domains_keyword
        results = detect_domains_keyword("I need a voltage regulator for my PCB circuit")
        names = [p.name for p in results]
        assert "electrical_engineering" in names

    def test_cybersecurity_keywords(self):
        from app.expert.router import detect_domains_keyword
        results = detect_domains_keyword("How do I harden the firewall and set up encryption?")
        names = [p.name for p in results]
        assert "cybersecurity" in names

    def test_robotics_keywords(self):
        from app.expert.router import detect_domains_keyword
        results = detect_domains_keyword("Tune the PID controller for the servo motor")
        names = [p.name for p in results]
        assert "robotics" in names

    def test_systems_engineering_keywords(self):
        from app.expert.router import detect_domains_keyword
        results = detect_domains_keyword("Create a requirements traceability matrix for the subsystem interface")
        names = [p.name for p in results]
        assert "systems_engineering" in names

    def test_inventor_keywords(self):
        from app.expert.router import detect_domains_keyword
        results = detect_domains_keyword("I want to invent a novel mechanism for this concept")
        names = [p.name for p in results]
        assert "inventor" in names

    def test_cad_keywords(self):
        from app.expert.router import detect_domains_keyword
        results = detect_domains_keyword("Create an assembly drawing in SolidWorks with GD&T dimensions")
        names = [p.name for p in results]
        assert "cad_designer" in names

    def test_prototype_keywords(self):
        from app.expert.router import detect_domains_keyword
        results = detect_domains_keyword("Build a prototype breadboard for the bench test")
        names = [p.name for p in results]
        assert "prototype_builder" in names

    def test_max_3_results(self):
        from app.expert.router import detect_domains_keyword
        results = detect_domains_keyword(
            "debug the code circuit design for the robot prototype assembly drawing"
        )
        assert len(results) <= 3

    def test_no_match_returns_empty(self):
        from app.expert.router import detect_domains_keyword
        results = detect_domains_keyword("Hello, how are you today?")
        assert results == []


class TestSemanticDetection:
    """Test embedding-based semantic detection."""

    def test_cosine_similarity_identical(self):
        from app.expert.router import _cosine_similarity
        vec = [1.0, 0.0, 1.0]
        assert abs(_cosine_similarity(vec, vec) - 1.0) < 0.001

    def test_cosine_similarity_orthogonal(self):
        from app.expert.router import _cosine_similarity
        a = [1.0, 0.0]
        b = [0.0, 1.0]
        assert abs(_cosine_similarity(a, b)) < 0.001

    def test_cosine_similarity_zero_vector(self):
        from app.expert.router import _cosine_similarity
        assert _cosine_similarity([0, 0, 0], [1, 2, 3]) == 0.0

    def test_semantic_detection_with_embeddings(self):
        """Semantic detection uses embeddings when available."""
        mock_embs = [[0.1] * 384] * 14  # 14 profiles
        query_emb = [0.1] * 384  # Will have high similarity

        with patch("app.expert.router._profile_embeddings", mock_embs), \
             patch("app.memory.embeddings.embed_text", return_value=query_emb):
            from app.expert.router import detect_domains_semantic
            results = detect_domains_semantic("test query")
            # With identical embeddings, all should match (cosine=1.0)
            assert len(results) == 3  # Max 3

    def test_semantic_fallback_to_none(self):
        """Returns empty when embeddings unavailable."""
        with patch("app.expert.router._profile_embeddings", None), \
             patch("app.expert.router._compute_profile_embeddings", return_value=None):
            from app.expert.router import detect_domains_semantic
            results = detect_domains_semantic("test query")
            assert results == []


class TestDetectDomains:
    """Test the unified detect_domains function."""

    def test_detect_domains_semantic_first(self):
        """detect_domains tries semantic first."""
        mock_profile = MagicMock()
        mock_profile.display_name = "Test"
        with patch("app.expert.router.detect_domains_semantic", return_value=[mock_profile]):
            from app.expert.router import detect_domains
            results = detect_domains("test query")
            assert results == [mock_profile]

    def test_detect_domains_keyword_fallback(self):
        """Falls back to keyword when semantic returns empty."""
        with patch("app.expert.router.detect_domains_semantic", return_value=[]):
            from app.expert.router import detect_domains
            results = detect_domains("debug my Python code")
            names = [p.name for p in results]
            assert "software_engineering" in names


class TestEnhancePrompt:
    """Test prompt enhancement with domain context."""

    def test_enhance_single_domain(self):
        from app.expert.profiles import SOFTWARE_ENGINEERING
        from app.expert.router import enhance_prompt
        result = enhance_prompt([SOFTWARE_ENGINEERING], "Base prompt.")
        assert "Software Engineer" in result
        assert "Base prompt." in result
        assert SOFTWARE_ENGINEERING.planning_prompt in result

    def test_enhance_multi_domain(self):
        from app.expert.profiles import ELECTRICAL_ENGINEERING, MECHANICAL_ENGINEERING
        from app.expert.router import enhance_prompt
        result = enhance_prompt([MECHANICAL_ENGINEERING, ELECTRICAL_ENGINEERING], "Base.")
        assert "Mechanical Engineer" in result
        assert "Electrical Engineer" in result
        assert "Multiple domains detected" in result

    def test_enhance_empty_profiles(self):
        from app.expert.router import enhance_prompt
        result = enhance_prompt([], "Base prompt.")
        assert result == "Base prompt."

    def test_get_domain_tools_union(self):
        from app.expert.profiles import DIAGNOSTICS, SOFTWARE_ENGINEERING
        from app.expert.router import get_domain_tools
        tools = get_domain_tools([SOFTWARE_ENGINEERING, DIAGNOSTICS])
        assert "files_readonly" in tools
        assert "system_status" in tools
