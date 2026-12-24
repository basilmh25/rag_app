from controllers import BaseController, DataController
from controllers.ProjectController import ProjectController
import os
import re
from models.enums.processEnums import processingenum
from langchain_community.document_loaders import TextLoader
from langchain_community.document_loaders import PyMuPDFLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter

class ProcessController(BaseController.BaseController):

    # Matches a '====...====' delimiter line, a title line, then another
    # '====...====' delimiter line — the section-header pattern used in
    # the knowledge-base .txt files.
    SECTION_PATTERN = re.compile(r"={10,}\s*\n(.*?)\n={10,}\s*\n", re.MULTILINE)

    def __init__(self, project_id: str):
        super().__init__()
        self.project_id = project_id
        self.project_path = ProjectController().get_project_path(project_id=project_id)
        
    def get_file_extension(self, file_id: str) -> str:
        return os.path.splitext(file_id)[-1]

    def get_file_loader(self, file_id: str):
        file_extension = self.get_file_extension(file_id)
        file_path = os.path.join(self.project_path, file_id)

        if not os.path.exists(file_path):
            return None

        if file_extension == processingenum.TXT.value:
            return TextLoader(file_path,encoding='utf-8')
        elif file_extension == processingenum.PDF.value:
            return PyMuPDFLoader(file_path)
        return None

    def get_file_content(self, file_id: str):
        loader = self.get_file_loader(file_id)
        if loader:
            return loader.load()
        return None

    def split_into_sections(self, text: str) -> list[dict]:
        """
        Splits raw text on '====...====\\ntitle\\n====...====' delimiters
        into (title, body) sections, so a later size-based splitter can
        never merge two unrelated topics into one chunk.

        Text with no delimiters (e.g. plain PDFs without this convention)
        falls back to being treated as a single untitled section.
        """
        matches = list(self.SECTION_PATTERN.finditer(text))

        if not matches:
            return [{"title": None, "body": text.strip()}] if text.strip() else []

        sections = []

        leading = text[: matches[0].start()].strip()
        if leading:
            sections.append({"title": None, "body": leading})

        for i, m in enumerate(matches):
            title = m.group(1).strip()
            body_start = m.end()
            body_end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            body = text[body_start:body_end].strip()
            if body:
                sections.append({"title": title, "body": body})

        return sections


    def process_file_content(self, file_content: list, file_id: str, chunk_size: int = 500, chunk_overlap: int = 50):
        content = self.get_file_content(file_id)
        text_splitter = RecursiveCharacterTextSplitter(chunk_size=chunk_size, chunk_overlap=chunk_overlap, length_function=len)

        file_content_text = []
        file_content_metadata = []

        for rec in file_content:
            base_metadata = dict(rec.metadata) if rec.metadata else {}
            sections = self.split_into_sections(rec.page_content)

            for section in sections:
                meta = dict(base_metadata)
                if section["title"]:
                    meta["section_title"] = section["title"]

                # Prefix the title into the chunk text so the embedding
                # captures topic context even if the section gets further
                # split below.
                body = section["body"]
                text = f"{section['title']}\n{body}" if section["title"] else body

                file_content_text.append(text)
                file_content_metadata.append(meta)

        # Each section is passed as an independent text — create_documents()
        # runs split_text() on every entry separately, so a chunk can never
        # span two different sections regardless of chunk_size. Sections
        # shorter than chunk_size come back as a single chunk; longer ones
        # get further split with overlap as before.
        chunks = text_splitter.create_documents(file_content_text, metadatas=file_content_metadata)
        return chunks
        