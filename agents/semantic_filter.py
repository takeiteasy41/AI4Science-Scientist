import numpy as np
from typing import List, Dict, Tuple, Optional
import re
import math
import requests

from agents.literature_connectors import (
    EuropePMCConnector,
    OpenAlexConnector,
    normalize_doi,
    normalize_title_for_match,
    reconstruct_openalex_abstract,
)
from core.settings import LiteratureSearchConfig

try:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity
    HAS_SKLEARN = True
except ImportError:
    HAS_SKLEARN = False


class SimpleKeywordSimilarity:
    def __init__(self):
        pass
    
    def _preprocess_text(self, text: str) -> str:
        if not text:
            return ""
        text = text.lower()
        text = re.sub(r'[^\w\s]', ' ', text)
        text = re.sub(r'\s+', ' ', text)
        return text.strip()
    
    def _get_word_set(self, text: str) -> set:
        words = self._preprocess_text(text).split()
        return set(words)
    
    def _jaccard_similarity(self, text1: str, text2: str) -> float:
        set1 = self._get_word_set(text1)
        set2 = self._get_word_set(text2)
        if not set1 or not set2:
            return 0.0
        intersection = len(set1 & set2)
        union = len(set1 | set2)
        return intersection / union if union > 0 else 0.0
    
    def compute_similarities(self, query: str, documents: List[str]) -> List[float]:
        return [self._jaccard_similarity(query, doc) for doc in documents]


class SemanticFilter:
    def __init__(self, similarity_threshold: float = 0.15):
        self.similarity_threshold = similarity_threshold
        
        if HAS_SKLEARN:
            self.vectorizer = TfidfVectorizer(
                max_features=5000,
                stop_words='english',
                ngram_range=(1, 2),
                min_df=1,
                max_df=0.95
            )
        else:
            self.vectorizer = None
            
        self.fallback = SimpleKeywordSimilarity()
        self.fitted = False
    
    def _preprocess_text(self, text: str) -> str:
        if not text:
            return ""
        text = text.lower()
        text = re.sub(r'[^\w\s]', ' ', text)
        text = re.sub(r'\s+', ' ', text)
        return text.strip()
    
    def fit(self, documents: List[str]):
        if HAS_SKLEARN:
            processed = [self._preprocess_text(d) for d in documents]
            self.vectorizer.fit(processed)
        self.fitted = True
    
    def transform(self, documents: List[str]):
        if not HAS_SKLEARN:
            return None
        processed = [self._preprocess_text(d) for d in documents]
        return self.vectorizer.transform(processed)
    
    def compute_similarities(self, query: str, documents: List[str]) -> List[float]:
        if HAS_SKLEARN:
            query_processed = self._preprocess_text(query)
            all_texts = [query_processed] + [self._preprocess_text(d) for d in documents]
            
            tfidf_matrix = self.vectorizer.fit_transform(all_texts)
            query_vec = tfidf_matrix[0:1]
            doc_vecs = tfidf_matrix[1:]
            
            similarities = cosine_similarity(query_vec, doc_vecs)[0]
            return similarities.tolist()
        else:
            return self.fallback.compute_similarities(query, documents)
    
    def filter_by_similarity(
        self, 
        query: str, 
        papers: List[Dict],
        threshold: Optional[float] = None
    ) -> Tuple[List[Dict], List[Dict]]:
        if threshold is None:
            threshold = self.similarity_threshold
        
        if not papers:
            return [], []
        
        texts = [p.get("title", "") + " " + (p.get("abstract") or p.get("description") or "") 
                 for p in papers]
        
        try:
            similarities = self.compute_similarities(query, texts)
        except Exception as e:
            print(f"   [SemanticFilter] Error: {e}")
            return papers, []
        
        kept = []
        removed = []
        
        for i, (paper, sim) in enumerate(zip(papers, similarities)):
            paper_copy = paper.copy()
            paper_copy["semantic_similarity"] = sim
            
            if sim >= threshold:
                kept.append(paper_copy)
            else:
                removed.append(paper_copy)
        
        # Safeguard: if ALL papers would be removed, keep top papers
        if not kept and papers:
            print(f"   [SemanticFilter] Warning: threshold {threshold} too high, keeping top papers")
            sorted_papers = sorted(zip(papers, similarities), key=lambda x: x[1], reverse=True)
            keep_count = max(1, len(papers) // 3)
            kept = [p.copy() | {"semantic_similarity": s} for p, s in sorted_papers[:keep_count]]
            removed = [p.copy() | {"semantic_similarity": s} for p, s in sorted_papers[keep_count:]]
        
        return kept, removed
    
    def find_diverse_subset(
        self, 
        papers: List[Dict], 
        n: int = 10,
        min_similarity: float = 0.3
    ) -> List[Dict]:
        if not papers or n >= len(papers):
            return papers
        
        if not HAS_SKLEARN:
            return papers[:n]
        
        texts = [p.get("title", "") + " " + p.get("abstract", p.get("description", "")) 
                 for p in papers]
        
        try:
            tfidf_matrix = self.vectorizer.fit_transform([self._preprocess_text(t) for t in texts])
        except:
            return papers[:n]
        
        selected = []
        selected_indices = []
        
        similarities = cosine_similarity(tfidf_matrix)
        
        max_sim_row = similarities.sum(axis=1)
        first_idx = np.argmax(max_sim_row)
        selected.append(papers[first_idx])
        selected_indices.append(first_idx)
        
        while len(selected) < n:
            best_idx = None
            best_min_sim = -1
            
            for i in range(len(papers)):
                if i in selected_indices:
                    continue
                
                min_sim_to_selected = min(
                    similarities[i, j] for j in selected_indices
                )
                
                if min_sim_to_selected > best_min_sim:
                    best_min_sim = min_sim_to_selected
                    best_idx = i
            
            if best_idx is not None and best_min_sim >= min_similarity:
                selected.append(papers[best_idx])
                selected_indices.append(best_idx)
            else:
                break
        
        return selected


class CitationExpander:
    def __init__(self):
        self.base_url = "https://api.openalex.org/works"
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/json"})
        self.europe_pmc = EuropePMCConnector()
    
    def get_paper_by_doi(self, doi: str) -> Dict:
        normalized_doi = normalize_doi(doi)
        if not normalized_doi:
            return {}
        try:
            response = self.session.get(
                self.base_url,
                params={"filter": f"doi:{normalized_doi}", "per_page": 1},
                timeout=15,
            )
            if response.status_code == 200:
                data = response.json()
                results = data.get("results", [])
                if results:
                    return results[0]
        except Exception:
            pass
        return {}

    def get_paper_by_pmid(self, pmid: str) -> Dict:
        normalized_pmid = str(pmid or "").strip()
        if not normalized_pmid:
            return {}
        try:
            response = self.session.get(
                self.base_url,
                params={"filter": f"pmid:{normalized_pmid}", "per_page": 1},
                timeout=15,
            )
            if response.status_code == 200:
                data = response.json()
                results = data.get("results", [])
                if results:
                    return results[0]
        except Exception:
            pass
        return {}
    
    def get_paper_by_arxiv(self, arxiv_id: str) -> Dict:
        return {}

    def get_paper_by_title(self, title: str, year: Optional[int] = None) -> Dict:
        normalized_target = normalize_title_for_match(title)
        if not normalized_target:
            return {}
        try:
            response = self.session.get(
                self.base_url,
                params={"search": title, "per_page": 5},
                timeout=15,
            )
            if response.status_code == 200:
                data = response.json()
                for result in data.get("results", []):
                    normalized_candidate = normalize_title_for_match(result.get("title"))
                    if normalized_candidate != normalized_target:
                        continue
                    candidate_year = result.get("publication_year")
                    if year and candidate_year and candidate_year != year:
                        continue
                    return result
        except Exception:
            pass
        return {}
    
    def _fetch_openalex_works(self, filter_expression: str, limit: int) -> List[Dict]:
        try:
            response = self.session.get(
                self.base_url,
                params={"filter": filter_expression, "per_page": min(max(limit, 1), 10)},
                timeout=15,
            )
            if response.status_code == 200:
                payload = response.json()
                return [
                    item
                    for item in payload.get("results", [])
                    if isinstance(item, dict)
                ]
        except Exception:
            pass
        return []
    
    def get_citations(self, openalex_id: str, limit: int = 10) -> List[Dict]:
        if not openalex_id:
            return []
        return self._fetch_openalex_works(f"cites:{openalex_id}", limit=limit)
    
    def get_references(self, work: Dict, limit: int = 10) -> List[Dict]:
        referenced_works = [
            item
            for item in (work.get("referenced_works") or [])
            if str(item or "").strip()
        ][: max(limit, 0)]
        references: List[Dict] = []
        for ref_id in referenced_works:
            fetched = self._fetch_openalex_works(f"openalex:{ref_id}", limit=1)
            if fetched:
                references.append(fetched[0])
        return references

    def _normalize_openalex_work(self, work: Dict) -> Dict:
        normalized = OpenAlexConnector.normalize_work(work)
        if not normalized.get("abstract"):
            normalized["abstract"] = reconstruct_openalex_abstract(
                work.get("abstract_inverted_index")
            )
        return normalized

    def _resolve_seed_work(self, paper: Dict) -> Dict:
        doi = paper.get("doi")
        if doi:
            seed = self.get_paper_by_doi(doi)
            if seed:
                return seed

        pmid = str(paper.get("pmid") or "").strip()
        if pmid:
            seed = self.get_paper_by_pmid(pmid)
            if seed:
                return seed

        pmcid = str(paper.get("pmcid") or "").strip()
        if pmcid:
            epmc_seed = self.europe_pmc.fetch_core_record(pmcid=pmcid)
            if epmc_seed.get("doi"):
                seed = self.get_paper_by_doi(epmc_seed.get("doi"))
                if seed:
                    return seed
            if epmc_seed.get("pmid"):
                seed = self.get_paper_by_pmid(epmc_seed.get("pmid"))
                if seed:
                    return seed

        arxiv_id = str(paper.get("arxiv_id") or "").strip()
        if arxiv_id:
            seed = self.get_paper_by_arxiv(arxiv_id)
            if seed:
                return seed

        title = str(paper.get("title") or "").strip()
        year = paper.get("year")
        if title:
            seed = self.get_paper_by_title(title, year=year)
            if seed:
                return seed

        return {}
    
    def expand_papers(
        self, 
        papers: List[Dict], 
        citations_per_paper: int = LiteratureSearchConfig.CITATION_EXPANSION_CITATIONS_PER_PAPER,
        references_per_paper: int = LiteratureSearchConfig.CITATION_EXPANSION_REFERENCES_PER_PAPER
    ) -> List[Dict]:
        expanded = []
        seen_ids = set()
        
        for paper in papers:
            seed_key = (
                paper.get("doi")
                or paper.get("id")
                or paper.get("arxiv_id")
                or paper.get("title")
            )
            if not seed_key or seed_key in seen_ids:
                continue
            seen_ids.add(seed_key)
            expanded.append(paper)
            
            try:
                seed_work = self._resolve_seed_work(paper)
                if not seed_work:
                    continue

                openalex_id = seed_work.get("id", "")
                citations = self.get_citations(openalex_id, limit=citations_per_paper)
                for citation in citations:
                    normalized_citation = self._normalize_openalex_work(citation)
                    citation_key = (
                        normalized_citation.get("doi")
                        or normalized_citation.get("id")
                        or normalized_citation.get("title")
                    )
                    if citation_key and citation_key not in seen_ids:
                        seen_ids.add(citation_key)
                        expanded.append(normalized_citation)

                references = self.get_references(seed_work, limit=references_per_paper)
                for reference in references:
                    normalized_reference = self._normalize_openalex_work(reference)
                    reference_key = (
                        normalized_reference.get("doi")
                        or normalized_reference.get("id")
                        or normalized_reference.get("title")
                    )
                    if reference_key and reference_key not in seen_ids:
                        seen_ids.add(reference_key)
                        expanded.append(normalized_reference)
            except Exception:
                pass
        
        return expanded
