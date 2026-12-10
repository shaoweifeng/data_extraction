"""Compatibility adapter: both shared and legacy QA PDFs use private streaming."""
from django.http import Http404, HttpResponse
from core.services.file_response import private_file_response


def pdf_response(request, asset):
    try:
        return private_file_response(request, asset.raw_file,
            filename=asset.original_filename, content_type='application/pdf',
            as_attachment=False, allow_ranges=True, sha256=getattr(asset, 'sha256', ''))
    except Http404:
        return HttpResponse(status=404)
